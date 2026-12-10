import asyncio
from threading import Event

from tosai.orchestrator import agent, turn_stop

from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_owner_stop_cancels_upstream_and_persists_safe_progress(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(live_turn_progress=True)).status_code == 200
    waiting, cancelled = Event(), Event()

    async def send(self, session, text, **options):
        await self._emit({"type": "tool_call", "tool": "run_command", "args": {"command": "synthetic private detail"}})
        waiting.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(agent.Agent, "send", send)
    import httpx
    from tosai.orchestrator.api import app

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                     cookies=dict(alice.cookies), headers={"X-TosAI": "1"}) as client:
            sid = (await client.post("/sessions", json={"profile": PROFILE})).json()["id"]
            assert (await client.post(f"/sessions/{sid}/messages", json={"text": "Run a check"})).status_code == 202
            assert await asyncio.to_thread(waiting.wait, 3)
            task = turn_stop._tasks[(org, sid)]
            assert bob.post(f"/sessions/{sid}/stop").status_code == 404
            assert not cancelled.is_set()
            assert (await client.post(f"/sessions/{sid}/stop", headers={"X-TosAI": "0"})).status_code == 403
            assert (await client.post(f"/sessions/{sid}/stop")).json() == {"stopping": True}
            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)
            assert cancelled.is_set()
            batch = (await client.get(f"/sessions/{sid}/events")).json()
            assert not batch["busy"]
            assert batch["events"][-1] == {"type": "error", "text": "Turn stopped."}
            steps = [item for item in batch["events"] if item["type"] == "turn_step"]
            assert [(item["label"], item["state"]) for item in steps] == [
                ("Thinking", "running"), ("Thinking", "done"),
                ("Running a check", "running"), ("Running a check", "failed"),
            ]
            assert "synthetic private detail" not in repr(steps)
            replay = (await client.get(f"/sessions/{sid}/events", params={"after": batch["next"] - 2})).json()
            assert replay["events"] == batch["events"][-2:]

    asyncio.run(exercise())
    assert bob.get("/admin/turn-latency").status_code == 403
    assert platform.get("/admin/turn-latency").json()[0]["turns"] == 1
