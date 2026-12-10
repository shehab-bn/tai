import asyncio
import json
import subprocess
import sys
from threading import Event, Timer

from tosai.orchestrator import code_tools, project_live, state, workspace_process
from tosai.orchestrator.terminal_text import TerminalText
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_terminal_filters_controls_split_across_chunks():
    strip = TerminalText()
    assert strip.feed("start\x1b[3") == "start"
    assert strip.feed("1mred\x1b]8;;https://example.invalid") == "red"
    assert strip.feed("\x1b") == ""
    assert strip.feed("\\link\x07\x00\n") == "link\n"


def test_cancelled_capture_does_not_wait_for_command_timeout():
    stop = Event()
    flag = workspace_process.CANCEL.set(stop)
    with subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(5)"],
                          stdout=subprocess.PIPE) as child:
        timer = Timer(0.05, stop.set)
        timer.start()
        try:
            assert workspace_process.capture(child, timeout=2) == {"error": workspace_process.STOPPED}
        finally:
            child.kill()
            timer.join()
            workspace_process.CANCEL.reset(flag)


async def test_live_check_scope_cancellation_quota_and_stream_cap(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    await asyncio.to_thread(setup_plan, platform, org, monkeypatch)
    sid = (await asyncio.to_thread(alice.post, "/sessions", json={"profile": PROFILE})).json()["id"]
    who = (await asyncio.to_thread(alice.get, "/me")).json()["user"]
    chat = state.get(sid, who, org)
    assert not project_live.admit(chat, "synthetic-project")
    assert (await asyncio.to_thread(platform.put, "/admin/plans/starter",
                                    json=plan(live_project_checks=True, live_project_checks_per_day=1))).status_code == 200
    monkeypatch.setattr(code_tools, "project", lambda _: ("synthetic-project", None))
    events = []

    def simulate(session, command, args, *, on_output):
        assert workspace_process.CANCEL.get().is_set()
        on_output("first\x1b[31m")
        on_output("x" * 20000)
        return json.dumps({"error": workspace_process.STOPPED})

    monkeypatch.setattr(code_tools, "invoke", simulate)

    async def emit(event):
        events.append(event)
        if event["type"] == "project_check_started":
            url = f"/sessions/{sid}/project-checks/{event['run']}/stop"
            assert (await asyncio.to_thread(bob.post, url)).status_code == 404
            assert (await asyncio.to_thread(alice.post, url, headers={"X-TosAI": "0"})).status_code == 403
            assert (await asyncio.to_thread(alice.post, url)).status_code == 200

    assert json.loads(await project_live.run(chat, {"argv": ["npm", "test"]}, emit, None))["error"] == workspace_process.STOPPED
    assert events[-1]["status"] == "stopped"
    output = "".join(event["text"] for event in events if event["type"] == "project_check_terminal")
    assert len(output.encode()) == 16384 and "\x1b" not in output
    assert "limit reached" in await project_live.run(chat, {"argv": ["npm", "test"]}, emit, None)
