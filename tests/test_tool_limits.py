import asyncio
import io
import os
import shutil
import wave
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from tosai.servers import browser, media, media_limits


def test_media_paths_and_inputs(monkeypatch, tmp_path):
    root = tmp_path / "media"
    monkeypatch.setenv("TOSAI_MEDIA_DIR", str(root))
    root.mkdir()
    (root / "outside.mp4").symlink_to(tmp_path / "outside.mp4")
    for name in ("../outside.mp4", "outside.mp4", "jobs.json", "."):
        with pytest.raises(PermissionError):
            media._inside(name)
    clip = root / "clip.mp4"
    clip.write_bytes(b"abc")
    assert "-enable_drefs" in media_limits.input_args(clip)
    monkeypatch.setattr(media_limits, "FILE_LIMIT", 2)
    with pytest.raises(ValueError, match="size limit"):
        media_limits.input_args(clip)


def test_process_timeout_kills_child(tmp_path):
    pid_file = tmp_path / "pid"
    with pytest.raises(TimeoutError):
        asyncio.run(media_limits.run(
            sys.executable, "-c",
            "import os, pathlib, time; pathlib.Path('pid').write_text(str(os.getpid())); time.sleep(60)",
            cwd=tmp_path, timeout=1,
        ))
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_failed_render_keeps_previous_output(monkeypatch, tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    monkeypatch.setenv("TOSAI_MEDIA_DIR", str(root))
    output = root / "out.mp4"
    output.write_bytes(b"previous")

    async def failed(*args, **kwargs):
        Path(args[-1]).write_bytes(b"partial")
        return 1, "failed"

    monkeypatch.setattr(media, "run", failed)
    assert asyncio.run(media._render(output, ())) == (1, "failed")
    assert output.read_bytes() == b"previous"
    assert list(root.iterdir()) == [output]


def test_comfy_response_cap():
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"a" * 65536
            yield b"bc"

    async def check():
        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=Stream()))
        async with httpx.AsyncClient(transport=transport) as client:
            dest = io.BytesIO()
            with pytest.raises(ValueError, match="exceeds size limit"):
                await media_limits.receive(client, "GET", "http://test/view", limit=65537, dest=dest)
            assert dest.tell() == 65536

    asyncio.run(check())


def test_failed_comfy_download_leaves_no_partial_files(monkeypatch, tmp_path):
    root = tmp_path / "media"
    monkeypatch.setenv("TOSAI_MEDIA_DIR", str(root))
    entries = {"outputs": {"node": {"videos": [{"filename": "ok.mp4"}, {"filename": "../escape.mp4"}]}}}

    async def receive(*args, dest, **kwargs):
        dest.write(b"valid")

    monkeypatch.setattr(media, "receive", receive)
    with pytest.raises(ValueError, match="filename"):
        asyncio.run(media._download_outputs(None, "test", entries))
    assert list(root.iterdir()) == []


def test_browser_output_limits(monkeypatch):
    body = SimpleNamespace(evaluate=AsyncMock(return_value="text"))
    page = SimpleNamespace(url="about:blank", locator=lambda selector: body,
                           evaluate=AsyncMock(return_value=9_000_000), screenshot=AsyncMock())
    monkeypatch.setattr(browser, "_page", AsyncMock(return_value=page))
    assert asyncio.run(browser.page_text(max_chars=999_999)) == "text"
    assert body.evaluate.await_args.args[-1] == browser.MAX_TEXT
    with pytest.raises(ValueError, match="pixel limit"):
        asyncio.run(browser.screenshot(full_page=True))
    page.screenshot.assert_not_awaited()


def test_browser_tab_cap_and_session_cleanup(monkeypatch):
    ctx = SimpleNamespace(pages=[object()] * browser.MAX_TABS, close=AsyncMock())
    pw = SimpleNamespace(stop=AsyncMock())
    monkeypatch.setattr(browser, "_state", {"ctx": ctx, "pw": pw})
    monkeypatch.setattr(browser, "SESSION_SECONDS", 0)

    async def check():
        with pytest.raises(ValueError, match="tab limit"):
            await browser._page(new_tab=True)
        await browser._expire(ctx)
        assert browser._state == {}
        ctx.close.assert_awaited_once()
        pw.stop.assert_awaited_once()

    asyncio.run(check())


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
                    reason="requires local FFmpeg binaries")
def test_probe_and_concat_local_fixture(monkeypatch, tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    monkeypatch.setenv("TOSAI_MEDIA_DIR", str(root))
    with wave.open(str(root / "clip.wav"), "wb") as clip:
        clip.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        clip.writeframes(bytes(1600))

    async def check():
        assert (await media.probe_media("clip.wav"))["streams"][0]["sample_rate"] == "8000"
        with pytest.raises(PermissionError):
            await media.ffmpeg_concat(["clip.wav"], "joined.wav")
        monkeypatch.setattr(media, "gate", lambda *args: "test")
        result = await media.ffmpeg_concat(["clip.wav", "clip.wav"], "joined.wav")
        assert result["exit_code"] == 0, result
        with wave.open(str(root / "joined.wav"), "rb") as joined:
            assert joined.getnframes() == 1600

    asyncio.run(check())
