from fastapi.testclient import TestClient


def client(monkeypatch):
    monkeypatch.setenv("TOSAI_API_TOKENS", "t-op:alice:operator,t-view:bob:viewer")
    from tosai.orchestrator.api import app
    return TestClient(app)


def test_auth_and_me(monkeypatch):
    with client(monkeypatch) as c:
        assert c.get("/me").status_code == 401
        assert c.get("/me", headers={"Authorization": "Bearer nope"}).status_code == 401
        r = c.get("/me", headers={"Authorization": "Bearer t-op"}).json()
        assert r == {"user": "alice", "name": "alice", "role": "operator", "max_risk": "change",
                     "org_id": 1, "platform_admin": False, "staff_tools": True,
                     "attachment_limits": {"attachment_file_bytes": 10 * 1024**2,
                                           "attachment_text_bytes": 1024**2,
                                           "attachment_files_per_message": 5}}


def test_sessions_are_private(monkeypatch):
    with client(monkeypatch) as c:
        sid = c.post("/sessions", json={}, headers={"Authorization": "Bearer t-op"}).json()["id"]
        assert c.get(f"/sessions/{sid}/events", headers={"Authorization": "Bearer t-view"}).status_code == 404
        assert c.get(f"/sessions/{sid}/events", headers={"Authorization": "Bearer t-op"}).status_code == 200
        assert [s["id"] for s in c.get("/sessions", headers={"Authorization": "Bearer t-view"}).json()] == []


def test_audit_admin_only_and_servers(monkeypatch):
    with client(monkeypatch) as c:
        assert c.get("/audit", headers={"Authorization": "Bearer t-op"}).status_code == 403
        assert c.get("/servers", headers={"Authorization": "Bearer t-view"}).json()[0]["id"] == "dead"
        r = c.post("/policy/check", json={"command": "rm -rf /"}, headers={"Authorization": "Bearer t-view"}).json()
        assert r["risk"] == "denied"


def test_chat_transcript_and_context_survive_restart(monkeypatch):
    from tosai.orchestrator import chat_turn

    class FakeAgent:
        def __init__(self, approver, emit, *, stream_text):
            self.emit = emit

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        async def send(self, session, text):
            previous = [m["content"] for m in session.messages if m["role"] == "user"]
            reply = f"Previous: {', '.join(previous)}"
            session.messages.extend([
                {"role": "user", "content": text}, {"role": "assistant", "content": reply},
            ])
            session.save()
            self.emit({"type": "assistant", "text": reply})
            return reply

    monkeypatch.setattr(chat_turn, "Agent", FakeAgent)
    alice = {"Authorization": "Bearer t-op"}
    with client(monkeypatch) as c:
        sid = c.post("/sessions", json={"profile": "default"}, headers=alice).json()["id"]
        assert c.post(f"/sessions/{sid}/messages", json={"text": "first"}, headers=alice).status_code == 202
        transcript = _finished_events(c, sid, alice)
        assert transcript["events"] == [
            {"type": "user", "text": "first"},
            {"type": "assistant", "text": "Previous: "},
            {"type": "done", "text": "Previous: "},
        ]

    with client(monkeypatch) as c:
        assert c.get("/sessions", headers=alice).json() == [
            {"id": sid, "profile": "default", "busy": False, "title": "first"},
        ]
        assert c.get(f"/sessions/{sid}/events", headers=alice).json() == transcript
        assert c.get(f"/sessions/{sid}/events", headers={"Authorization": "Bearer t-view"}).status_code == 404
        assert c.post(f"/sessions/{sid}/messages", json={"text": "second"}, headers=alice).status_code == 202
        later = _finished_events(c, sid, alice, after=transcript["next"])
        assert later["next"] == 6
        assert later["events"][-1] == {"type": "done", "text": "Previous: first"}


def _finished_events(c, sid, headers, after=0):
    from time import monotonic, sleep

    deadline = monotonic() + 3
    while monotonic() < deadline:
        body = c.get(f"/sessions/{sid}/events", params={"after": after}, headers=headers).json()
        if not body["busy"]:
            return body
        sleep(0.01)
    raise AssertionError("turn did not finish")


def test_restart_interrupts_pending_approval_and_releases_chat(monkeypatch, isolated):
    import sqlite3
    from contextlib import closing

    from tosai.orchestrator import state
    from tosai.orchestrator.agent import ApprovalRequest

    alice = {"Authorization": "Bearer t-op"}
    bob = {"Authorization": "Bearer t-view"}
    with client(monkeypatch) as c:
        sid = c.post("/sessions", json={}, headers=alice).json()["id"]
        # Leave the database in the state that a process crash would leave.
        assert state.start(sid, "interrupted")
        req = ApprovalRequest("abandoned", sid, "mock_tool", {}, "change", "test")
        state.add_approval(req, timeout=60)
        assert c.get("/approvals", headers=alice).json() == [req.__dict__]
        assert c.get("/approvals", headers=bob).json() == []

    with client(monkeypatch) as c:
        assert c.get("/approvals", headers=alice).json() == []
        assert c.post("/approvals/abandoned", json={"approve": True}, headers=alice).status_code == 404
        transcript = c.get(f"/sessions/{sid}/events", headers=alice).json()
        assert transcript == {"busy": False, "next": 2, "events": [
            {"type": "user", "text": "interrupted"},
            {"type": "error", "text": "Turn interrupted by API restart."},
        ]}
        with closing(sqlite3.connect(isolated / "data" / "tosai.db")) as con:
            assert con.execute("SELECT interrupted FROM api_approvals WHERE id = ?", (req.id,)).fetchone() == (1,)

    with client(monkeypatch) as c:
        assert c.get(f"/sessions/{sid}/events", headers=alice).json() == transcript


def test_live_approval_respects_role_and_can_only_be_decided_once(monkeypatch):
    from tosai.orchestrator import api
    from tosai.orchestrator.agent import ApprovalRequest

    alice = {"Authorization": "Bearer t-op"}
    bob = {"Authorization": "Bearer t-view"}
    with client(monkeypatch) as c:
        sid = c.post("/sessions", json={}, headers=alice).json()["id"]
        req = ApprovalRequest("live", sid, "mock_tool", {}, "change", "test")

        async def wait_for_decision(*, task_status):
            # The approver registers the request before its first await.
            import asyncio
            task = asyncio.create_task(api._web_approver(req))
            await asyncio.sleep(0)
            task_status.started()
            return await task

        waiting, _ = c.portal.start_task(wait_for_decision)
        assert c.get("/approvals", headers=alice).json() == [req.__dict__]
        assert c.post("/approvals/live", json={"approve": True}, headers=bob).status_code == 403
        assert c.post("/approvals/live", json={"approve": False}, headers=alice).status_code == 200
        assert waiting.result(timeout=3) == (False, "alice")
        assert c.post("/approvals/live", json={"approve": True}, headers=alice).status_code == 404


def test_stream_uses_session_owner_and_resume_header(monkeypatch):
    from tosai.orchestrator import event_stream, state

    stream_frames = event_stream.frames

    async def first_frame(*args):
        from contextlib import aclosing

        async with aclosing(stream_frames(*args)) as frames:
            yield await anext(frames)

    monkeypatch.setattr(event_stream, "frames", first_frame)
    alice = {"Authorization": "Bearer t-op"}
    with client(monkeypatch) as c:
        sid = c.post("/sessions", json={}, headers=alice).json()["id"]
        path = f"/sessions/{sid}/stream"
        assert c.get(path).status_code == 401
        assert c.get(path, headers={"Authorization": "Bearer t-view"}).status_code == 404
        state.start(sid, "hello")
        state.finish(sid, {"type": "done", "text": "hi"})
        response = c.get(path + "?after=0", headers={**alice, "Last-Event-ID": "1"})
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.text.startswith("id: 2\n")
        assert '"type": "done"' in response.text
        assert '"type": "user"' not in response.text


def test_api_cannot_approve_retired_host_execution(monkeypatch):
    from concurrent.futures import Future

    from tosai.orchestrator import api, code_changes, state
    from tosai.orchestrator.agent import ApprovalRequest

    alice = {"Authorization": "Bearer t-op"}
    bob = {"Authorization": "Bearer t-view"}
    with client(monkeypatch) as c:
        sid = c.post("/sessions", json={}, headers=alice).json()["id"]
        req = ApprovalRequest("retired-check", sid, code_changes.CHECK_TOOL,
                              {"command": "npm test"}, "change", "fixture")
        state.add_approval(req, timeout=60)
        waiter = Future()
        monkeypatch.setitem(api._waiters, req.id, waiter)

        for headers in (bob, alice, alice):
            assert c.get("/approvals", headers=headers).json() == []
            response = c.post(f"/approvals/{req.id}", json={"approve": True}, headers=headers)
            assert response.status_code == 404
        assert not waiter.done()
