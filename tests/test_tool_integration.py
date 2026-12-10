"""Local tool integration tests with no dependency on live services."""

import asyncio
import json
import os
from functools import partial
from unittest.mock import patch

import httpx
import pytest

from tosai.core import approval, audit
from tosai.servers import browser, media


@pytest.mark.asyncio
async def test_comfyui_job_lifecycle(monkeypatch, tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    monkeypatch.setenv("TOSAI_MEDIA_DIR", str(root))
    monkeypatch.setenv("TOSAI_COMFYUI_URL", "http://comfy.invalid")
    (root / "workflow.json").write_text(json.dumps({"1": {"inputs": {"text": "original"}}}))
    inputs = {"1.text": "patched"}
    args = {"workflow_file": "workflow.json", "inputs": inputs}
    calls = []
    output = {"filename": "render.png", "subfolder": "", "type": "output"}

    def worker(request):
        assert request.url.host == "comfy.invalid"
        calls.append((request.method, request.url.path))
        if request.url.path == "/prompt":
            assert json.loads(request.content)["prompt"]["1"]["inputs"]["text"] == "patched"
            return httpx.Response(200, json={"prompt_id": "local-job"})
        if request.url.path == "/history/local-job":
            complete = calls.count(("GET", "/history/local-job")) == 2
            entry = {"status": {"completed": complete}}
            if complete:
                entry["outputs"] = {"1": {"images": [output]}}
            return httpx.Response(200, json={"local-job": entry})
        assert request.url.path == "/view"
        assert dict(request.url.params) == output
        return httpx.Response(200, content=b"simulated render")

    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(worker))
    with patch.object(media.httpx, "AsyncClient", client):
        with pytest.raises(PermissionError, match="approval"):
            await media.comfyui_submit(**args)
        assert calls == []
        token = approval.mint("comfyui_submit", args, "test-operator", "operator")
        queued = await media.comfyui_submit(**args, approval=token)
        assert queued["status"] == "queued"
        assert (await media.job_status(queued["id"]))["status"] == "running"
        done = await media.job_status(queued["id"])
        assert done["status"] == "done"
        assert done["outputs"] == [f"{queued['id']}_render.png"]
        assert (root / done["outputs"][0]).read_bytes() == b"simulated render"
        assert await media.job_status(queued["id"]) == done

    assert calls == [("POST", "/prompt"), ("GET", "/history/local-job"),
                     ("GET", "/history/local-job"), ("GET", "/view")]
    assert audit.verify()[0]


@pytest.mark.asyncio
async def test_browser_local_chrome(monkeypatch):
    executable = os.environ.get("TOSAI_TEST_CHROME")
    if not executable:
        pytest.skip("set TOSAI_TEST_CHROME to a local Chromium executable")
    from playwright.async_api import BrowserType

    launch = BrowserType.launch

    async def launch_local(self, **kwargs):
        assert kwargs["chromium_sandbox"]
        return await launch(self, **kwargs, executable_path=executable, args=[
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--proxy-server=http://offline.invalid:9",
            "--disable-background-networking",
        ])

    monkeypatch.setattr(BrowserType, "launch", launch_local)
    monkeypatch.delenv("TOSAI_CDP_URL", raising=False)
    monkeypatch.setattr(browser, "_state", {})
    monkeypatch.setattr(browser, "_lock", asyncio.Lock())
    url = "http://fixture.invalid/example"
    try:
        page = await browser._page()
        context = page.context
        expiry = browser._state["expiry"]
        await context.route("**/*", lambda route: route.fulfill(
            content_type="text/html", body="<title>Local fixture</title><body>sample text</body>",
        ) if route.request.url == url else route.abort())
        assert await browser.open_page(url) == {"url": url, "title": "Local fixture"}
        assert await browser.page_text(max_chars=6) == "sample"
        assert (await browser.screenshot()).data.startswith(b"\x89PNG\r\n\x1a\n")
        for _ in range(browser.MAX_TABS - 1):
            await browser._page(new_tab=True)
        with pytest.raises(ValueError, match="tab limit"):
            await browser._page(new_tab=True)
        expiry.cancel()
        with pytest.raises(asyncio.CancelledError):
            await expiry
        monkeypatch.setattr(browser, "SESSION_SECONDS", 0)
        await browser._expire(context)
        assert browser._state == {}
        assert page.is_closed()
    finally:
        if browser._state:
            expiry = browser._state["expiry"]
            expiry.cancel()
            await asyncio.gather(expiry, return_exceptions=True)
            await browser._close_session()


@pytest.mark.asyncio
async def test_browser_local_chrome_cdp(monkeypatch, tmp_path):
    executable = os.environ.get("TOSAI_TEST_CHROME")
    if not executable:
        pytest.skip("set TOSAI_TEST_CHROME to a local Chromium executable")
    from playwright.async_api import async_playwright

    profile = tmp_path / "chrome"
    endpoint_file = profile / "DevToolsActivePort"
    chrome = await asyncio.create_subprocess_exec(
        executable,
        "--headless",
        f"--user-data-dir={profile}",
        "--remote-debugging-address=127.0.0.1",
        "--remote-debugging-port=0",
        "--host-resolver-rules=MAP * ~NOTFOUND",
        "--proxy-server=http://127.0.0.1:9",
        "--disable-background-networking",
        "--no-first-run",
        "about:blank",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    monkeypatch.setattr(browser, "_state", {})
    monkeypatch.setattr(browser, "_lock", asyncio.Lock())
    try:
        async with asyncio.timeout(15):
            while True:
                if chrome.returncode is not None:
                    pytest.fail(f"Chrome exited before CDP was ready ({chrome.returncode})")
                if endpoint_file.is_file():
                    lines = endpoint_file.read_text().splitlines()
                    if len(lines) == 2:
                        break
                await asyncio.sleep(0.05)
        port, socket_path = lines
        assert socket_path.startswith("/devtools/browser/")
        endpoint = f"ws://127.0.0.1:{int(port)}{socket_path}"
        monkeypatch.setenv("TOSAI_CDP_URL", endpoint)

        async with async_playwright() as observer:
            connection = await observer.chromium.connect_over_cdp(endpoint, timeout=10_000)
            original = connection.contexts[0].pages[0]
            await original.set_content("<title>Original tab</title>")

            page = await browser._page()
            context = page.context
            url = "http://fixture.invalid/cdp"
            await context.route("**/*", lambda route: route.fulfill(
                content_type="text/html", body="<title>CDP fixture</title><body>sample text</body>",
            ) if route.request.url == url else route.abort())
            assert await browser.open_page(url) == {"url": url, "title": "CDP fixture"}
            assert await browser.page_text(max_chars=6) == "sample"
            assert (await browser.screenshot()).data.startswith(b"\x89PNG\r\n\x1a\n")
            assert await original.title() == "Original tab"
            # Inspect Chrome's target metadata because both connections can see the tabs.
            targets = await connection.new_browser_cdp_session()
            target_infos = (await targets.send("Target.getTargets"))["targetInfos"]
            contexts_by_url = {
                target["url"]: target["browserContextId"]
                for target in target_infos if target["type"] == "page"
            }
            assert contexts_by_url[url] != contexts_by_url["about:blank"]

            for _ in range(browser.MAX_TABS - 1):
                await browser._page(new_tab=True)
            with pytest.raises(ValueError, match="tab limit"):
                await browser._page(new_tab=True)

            expiry = browser._state["expiry"]
            expiry.cancel()
            await asyncio.gather(expiry, return_exceptions=True)
            monkeypatch.setattr(browser, "SESSION_SECONDS", 0)
            await browser._expire(context)
            assert page.is_closed()
            assert browser._state == {}
            assert await original.title() == "Original tab"
    finally:
        try:
            if browser._state:
                expiry = browser._state["expiry"]
                expiry.cancel()
                await asyncio.gather(expiry, return_exceptions=True)
                await browser._close_session()
        finally:
            if chrome.returncode is None:
                chrome.kill()
            await chrome.wait()
