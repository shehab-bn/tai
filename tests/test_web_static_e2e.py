"""Optional offline E2E against the built static dashboard and a simulated API."""
import json
import os
from pathlib import Path

import pytest


def test_dashboard_sign_in_picker_and_step_replay():
    export = os.getenv("TOSAI_E2E_WEB_OUT", "")
    chrome = os.getenv("TOSAI_E2E_CHROME", "")
    if not export or not chrome:
        pytest.skip("Set TOSAI_E2E_WEB_OUT and TOSAI_E2E_CHROME for offline browser checks.")
    from playwright.sync_api import sync_playwright

    root = Path(export).resolve()
    profiles = [{"profile": "display:auto", "label": "Auto"}, {"profile": "display:demo:fast", "label": "Demo · Fast"}]
    identity = {"user": "viewer@example.test", "name": "Viewer", "role": "viewer",
                "org_id": 2, "platform_admin": False, "staff_tools": False, "live_turn_progress": True}
    events = [
        {"type": "user", "text": "A synthetic question"},
        {"type": "turn_step", "step": 1, "label": "Thinking", "state": "done", "elapsed_ms": 50},
        {"type": "assistant", "model": "Demo · Fast", "display_model": True, "text": "A synthetic answer"},
    ]
    request_body = {}
    signed_in = False

    def respond(route):
        nonlocal signed_in
        from urllib.parse import urlsplit

        url = urlsplit(route.request.url)
        if url.hostname != "tosai.test":
            route.abort()
            return
        if not url.path.startswith("/api/"):
            target = (root / url.path.removeprefix("/")).resolve()
            if not target.is_relative_to(root):
                route.abort()
                return
            if target.is_dir():
                target /= "index.html"
            if target.is_file():
                route.fulfill(path=str(target))
            else:
                route.fulfill(status=404, body="Not found")
            return
        path = url.path
        value, status = [], 200
        if path == "/api/me":
            value, status = (identity, 200) if signed_in else ({"detail": "Sign in"}, 401)
        elif path == "/api/auth/login":
            request_body["login"] = route.request.post_data_json
            signed_in = True
            value = identity
        elif path == "/api/model-routes":
            value = profiles
        elif path == "/api/sessions":
            value = [{"id": "synthetic", "profile": "display:auto", "busy": False, "title": "A chat"}]
        elif path == "/api/settings/language":
            value = {"enabled": False, "locale": "en", "answer": "auto"}
        elif path == "/api/sessions/synthetic/stream":
            batch = json.dumps({"events": events, "next": len(events), "busy": False})
            route.fulfill(content_type="text/event-stream", body=f"id: 3\ndata: {batch}\n\n")
            return
        elif path.endswith("/messages"):
            request_body["message"] = route.request.post_data_json
            status, value = 202, {"accepted": True}
        route.fulfill(status=status, json=value)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, args=["--disable-background-networking"])
        try:
            page = browser.new_page(service_workers="block")
            page.route("**/*", respond)
            page.goto("https://tosai.test/")
            page.get_by_label("Email").fill("viewer@example.test")
            page.get_by_label("Password", exact=True).fill("synthetic password")
            page.get_by_role("button", name="Continue").click()
            page.get_by_role("button", name="A chat").click()
            page.get_by_role("combobox", name="Model").select_option("display:demo:fast")
            page.get_by_text("A synthetic answer").first.wait_for()
            page.get_by_text("Answered by Demo · Fast").first.wait_for()
            page.get_by_role("textbox", name="Message").fill("A follow-up")
            page.get_by_role("button", name="Send message").click()
            page.wait_for_function("document.querySelector('textarea')?.value === ''")
            assert request_body["message"]["profile"] == "display:demo:fast"
        finally:
            browser.close()
