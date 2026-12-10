import asyncio
from dataclasses import replace

import pytest
from fastapi import HTTPException

from tosai.orchestrator import code_changes, staff_changes, state


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "project"
    (root / "src").mkdir(parents=True)
    monkeypatch.setenv("TOSAI_PROJECT_ROOTS", str(root))
    with state._db() as con:
        state.project_tables(con)
        con.execute("INSERT INTO api_projects VALUES (?, ?, ?, ?, ?)",
                    ("staff-project", state.STAFF_ORG, "staff", "Staff", str(root)))
    chat = state.ChatSession("staff-chat", "staff", "admin", "default", [], state.STAFF_ORG)
    state.create(chat, "staff-project")
    return root, chat


def edit(chat, decide, *, create=False):
    events = []

    async def approve(request):
        assert request.tool == code_changes.TOOL
        assert request.args["path"] == "src/main"
        assert "+after" in request.args["diff"]
        return decide(), chat.user

    async def emit(event):
        events.append(event)

    args = {"content": "after"} if create else {"old": "before", "new": "after"}
    result = asyncio.run(code_changes.dispatch(
        chat, "write_file" if create else "edit_file", {"path": "src/main", **args}, approve, emit,
    ))
    return result, events


@pytest.mark.parametrize("create", [False, True])
def test_staff_approval_backup_and_undo(project, create):
    root, chat = project
    file = root / "src/main"
    if not create:
        file.write_text("before")
        file.chmod(0o751)
    assert "declined" in edit(chat, lambda: False, create=create)[0]
    assert file.exists() is not create

    def accept():
        assert file.exists() is not create
        return True

    result, events = edit(chat, accept, create=create)
    assert result == "Approved change applied."
    assert file.read_text() == "after"
    if not create:
        assert file.stat().st_mode & 0o777 == 0o751
    change = events[-1]["change"]
    with state._db() as con:
        assert con.execute("SELECT before FROM staff_code_backups WHERE id=?", (change,)).fetchone() == (
            None if create else b"before",
        )
    other_chat = replace(chat, id="another-chat")
    state.create(other_chat, "staff-project")
    with pytest.raises(HTTPException) as denied:
        code_changes.undo(other_chat, change)
    assert denied.value.status_code == 404
    assert code_changes.undo(chat, change) == "src/main"
    if create:
        assert not file.exists()
    else:
        assert file.read_text() == "before"
    with pytest.raises(HTTPException) as replay:
        code_changes.undo(chat, change)
    assert replay.value.status_code == 404


@pytest.mark.parametrize("swap", ["file", "parent", "root"])
def test_staff_refuses_swaps_after_preview(project, swap):
    root, chat = project
    file = root / "src/main"
    file.write_text("before")
    outside = root.parent / "outside"
    outside.mkdir()
    (outside / "main").write_text("before")

    def change_target():
        if swap == "file":
            file.unlink()
            file.symlink_to(outside / "main")
        elif swap == "parent":
            file.parent.rename(root / "old")
            file.parent.symlink_to(outside)
        else:
            root.rename(root.parent / "old")
            (root / "src").mkdir(parents=True)
            file.write_text("before")
        return True

    assert "changed" in edit(chat, change_target)[0]
    assert file.read_text() == (outside / "main").read_text() == "before"


def test_staff_undo_refuses_later_replacement(project):
    root, chat = project
    file = root / "src/main"
    file.write_text("before")
    _, events = edit(chat, lambda: True)
    new = root / "replacement"
    new.write_text("after")
    new.replace(file)
    with pytest.raises(HTTPException) as changed:
        code_changes.undo(chat, events[-1]["change"])
    assert changed.value.status_code == 409
    assert file.read_text() == "after"


def test_staff_edit_requires_durable_backup(project, monkeypatch):
    root, chat = project
    file = root / "src/main"
    file.write_text("before")

    def fail(*args):
        raise OSError("backup unavailable")

    monkeypatch.setattr(staff_changes, "_save", fail)
    assert "changed" in edit(chat, lambda: True)[0]
    assert file.read_text() == "before"
    assert list(file.parent.iterdir()) == [file]


def test_staff_chat_uses_human_approval_endpoint(project, monkeypatch):
    import json
    import time
    from types import SimpleNamespace

    from test_api import client
    from tosai.orchestrator import router

    root, _ = project
    file = root / "src/main"
    file.write_text("before")
    alice = {"Authorization": "Bearer t-op"}
    bob = {"Authorization": "Bearer t-view"}

    async def complete(messages, tools, profile, **kwargs):
        if messages[-1]["role"] == "user":
            assert "edit_file" in {item["function"]["name"] for item in tools}
            args = json.dumps({"path": "src/main", "old": "before", "new": "after"})
            call = SimpleNamespace(id="staff-edit", function=SimpleNamespace(name="edit_file", arguments=args))
            return SimpleNamespace(content=None, tool_calls=[call]), "mock"
        return SimpleNamespace(content=messages[-1]["content"], tool_calls=[]), "mock"

    monkeypatch.setattr(router, "complete", complete)
    with client(monkeypatch) as c:
        registered = c.post("/projects", json={"name": "Project", "root": str(root)}, headers=alice)
        assert registered.status_code == 201
        sid = c.post("/sessions", json={"project_id": registered.json()["id"]}, headers=alice).json()["id"]
        base = f"/sessions/{sid}"
        assert c.post(base + "/messages", json={"text": "Edit main"}, headers=alice).status_code == 202
        for _ in range(150):
            pending = c.get("/approvals", headers=alice).json()
            if pending:
                break
            time.sleep(0.02)
        change = pending[0]["id"]
        decision = f"/approvals/{change}"
        assert file.read_text() == "before"
        assert c.post(decision, json={"approve": True}, headers=bob).status_code == 404
        assert c.post(decision, json={"approve": True}, headers=alice).status_code == 200
        assert c.post(decision, json={"approve": True}, headers=alice).status_code == 404
        for _ in range(150):
            events = c.get(base + "/events", headers=alice).json()
            if not events["busy"]:
                break
            time.sleep(0.02)
        assert file.read_text() == "after"
        undo = base + f"/project-edits/{change}/undo"
        assert c.post(undo, headers=bob).status_code == 404
        assert c.post(undo, headers=alice).status_code == 204
        assert file.read_text() == "before"
