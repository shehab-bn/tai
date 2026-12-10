import json
import time

import pytest
from types import SimpleNamespace

from test_api import client
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan
from tosai.core import audit
from tosai.orchestrator import code_tools, router, state
from tosai.servers import code


def invoke(chat, tool, **args):
    return json.loads(code_tools.invoke(chat, tool, args))


def test_staff_file_tools_and_proposals(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "project"
    root.mkdir()
    outside = root.parent / "outside"
    outside.write_text("outside needle")
    (root / "src").mkdir()
    (root / "src/main.txt").write_text("first\nneedle\n")
    (root / "duplicate").write_text("aaa")
    (root / "large").write_bytes(b"x" * (code.MAX_BYTES + 1))
    (root / ".env.test-fixture").write_text("needle")
    (root / "ignore.txt").write_text("needle")
    (root / ".gitignore").write_text("ignore.txt\n")
    (root / "link").symlink_to(outside)
    (root / "linked-dir").symlink_to(outside.parent)
    (root / "hard").hardlink_to(outside)
    monkeypatch.setenv("TOSAI_PROJECT_ROOTS", str(root))
    staff = state.STAFF_ORG
    with state._db() as con:
        state.project_tables(con)
        con.execute("INSERT INTO api_projects VALUES (?, ?, ?, ?, ?)",
                    ("p", staff, "staff", "Project", str(root)))
    chat = state.ChatSession("project-chat", "staff", "admin", "default", [], staff)
    state.create(chat, "p")
    assert invoke(chat, "read_file", path="src/main.txt", start=2, end=2) == {"content": "needle\n"}
    assert invoke(chat, "search", query="needle") == {
        "matches": [{"path": "src/main.txt", "line": 2, "text": "needle"}],
    }
    assert set(invoke(chat, "list_dir")["entries"]) == {"src/", "ignore.txt", "duplicate", "large", ".gitignore"}
    for path in ("../outside", str(outside), "link", "linked-dir/outside", "hard",
                 ".env.test-fixture", "credentials.json", "id_test", "data/db", "large"):
        assert "error" in invoke(chat, "read_file", path=path)
    assert "error" in invoke(chat, "edit_file", path="duplicate", old="aa", new="b")
    assert "error" in invoke(chat, "write_file", path="link", content="no")
    assert "error" in invoke(chat, "read_file", path="src/main.txt", org_id=2)
    assert "-needle\n+new\n" in invoke(chat, "edit_file", path="src/main.txt", old="needle", new="new")["diff"]
    assert invoke(chat, "write_file", path="src/new.txt", content="new\n")["proposal_only"]
    assert (root / "src/main.txt").read_text() == "first\nneedle\n"
    assert not (root / "src/new.txt").exists()
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    assert "error" in invoke(chat, "list_dir")


def test_project_commands_use_guarded_reads_and_a_disposable_snapshot(tmp_path, monkeypatch):
    from tosai.orchestrator import workspace_runner

    root = tmp_path.resolve() / "project"
    root.mkdir()
    (root / "source.txt").write_text("source")
    for dependency in ("node_modules", ".venv"):
        (root / dependency).mkdir()
        (root / dependency / "package").write_text("host dependency")
    (root / ".env.synthetic").write_text("synthetic")
    (root / "credentials.fixture").write_text("synthetic")
    (root / "alias").symlink_to(root / "source.txt")
    monkeypatch.setenv("TOSAI_PROJECT_ROOTS", str(root))
    with state._db() as con:
        state.project_tables(con)
        con.execute("INSERT INTO api_projects VALUES (?, ?, ?, ?, ?)",
                    ("p", state.STAFF_ORG, "staff", "Project", str(root)))
    chat = state.ChatSession("project-chat", "staff", "admin", "default", [], state.STAFF_ORG)
    state.create(chat, "p")

    def run(files, quota, argv, **scope):
        assert files == {"source.txt": b"source"}
        assert argv == ("npm", "test")
        assert scope == {"org_id": state.STAFF_ORG, "org_limit": 1}
        return {"exit_code": 0, "output": "ok"}

    monkeypatch.setattr(workspace_runner, "configuration", lambda: None)
    monkeypatch.setattr(workspace_runner, "execute", run)
    assert set(invoke(chat, "run_command", argv=["ls"])["entries"]) == {"node_modules/", "source.txt"}
    assert invoke(chat, "run_command", argv=["cat", "source.txt"]) == {"content": "source"}
    for path in ("alias", ".env.synthetic", "credentials.fixture"):
        assert "error" in invoke(chat, "run_command", argv=["cat", path])
    assert "sandbox" in invoke(chat, "run_command", argv=["npm", "test"])["error"]
    monkeypatch.setattr(workspace_runner, "configuration", lambda: ("socket", "image", "runc"))
    assert invoke(chat, "run_command", argv=["npm", "test"])["output"] == "ok"
    chat.role = "viewer"
    assert "error" in invoke(chat, "run_command", argv=["npm", "test"])
    chat.user = "another-user"
    assert "error" in invoke(chat, "run_command", argv=["npm", "test"])


def test_staff_file_panel_requires_chat_ownership_and_safe_paths(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "project"
    root.mkdir()
    (root / "source.txt").write_text("source")
    (root / "credentials.fixture").write_text("synthetic")
    (root / "alias").symlink_to(root / "source.txt")
    monkeypatch.setenv("TOSAI_PROJECT_ROOTS", str(root))
    alice = {"Authorization": "Bearer t-op"}
    bob = {"Authorization": "Bearer t-view"}
    with client(monkeypatch) as c:
        project = c.post("/projects", json={"name": "Project", "root": str(root)}, headers=alice).json()
        chat = c.post("/sessions", json={"project_id": project["id"]}, headers=alice).json()
        url = f"/sessions/{chat['id']}/project-files"
        assert c.get(url).status_code == 401
        assert c.get(url, headers=alice).json() == {"entries": ["source.txt"]}
        assert c.get(url, headers=bob).status_code == 404
        for path in ("alias", "credentials.fixture", "../source.txt"):
            assert c.get(url, params={"view": "file", "path": path}, headers=alice).status_code == 404
        params = {"view": "file", "path": "source.txt"}
        assert c.get(url, params=params, headers=alice).json() == {"content": "source"}
        assert c.get(url, params=params, headers=bob).status_code == 404


def test_path_swap_rejects_symlink(tmp_path):
    base = tmp_path.resolve()
    root = base / "project"
    root.mkdir()
    folder = root / "src"
    folder.mkdir()
    (base / "outside").write_text("outside")
    with code.project_root(root) as fd:
        folder.rename(root / "old-src")
        folder.symlink_to(base)
        with pytest.raises(OSError):
            code.read(fd, "src/outside")


def test_cloud_file_tools_scope_and_proposal(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(tools=["coding"], monthly_tokens=100000, max_chat_chars=100000, requests_per_minute=10)).status_code == 200
    project = alice.post("/projects", json={"name": "Code"}).json()["id"]
    sid = alice.post("/sessions", json={"profile": PROFILE, "project_id": project}).json()["id"]
    workspace = f"/sessions/{sid}/workspace"
    assert alice.put(workspace).status_code == 200
    assert alice.put(workspace + "/file?path=main", content=b"hello\n").status_code == 204
    assert alice.put(workspace + "/file?path=credentials.fixture", content=b"synthetic marker").status_code == 204
    panel = f"/sessions/{sid}/project-files"
    assert alice.put(workspace + "/file?path=src/app.txt", content=b"<script>fixture</script>").status_code == 204
    assert alice.get(panel).json() == {"entries": ["main", "src/"]}
    assert alice.get(panel, params={"path": "src"}).json() == {"entries": ["app.txt"]}
    assert alice.get(panel, params={"view": "file", "path": "src/app.txt"}).json() == {
        "content": "<script>fixture</script>",
    }
    for path in ("../main", "/main", "credentials.fixture"):
        assert alice.get(panel, params={"view": "file", "path": path}).status_code == 404
    for params in ({}, {"view": "file", "path": "main"}):
        assert bob.get(panel, params=params).status_code == 404
    chat = SimpleNamespace(id=sid, org_id=org, user=alice.get("/me").json()["user"])
    assert invoke(chat, "read_file", path="main") == {"content": "hello\n"}
    assert "error" in invoke(chat, "read_file", path="credentials.fixture")
    assert invoke(chat, "search", query="synthetic marker") == {"matches": []}
    assert invoke(chat, "edit_file", path="main", old="hello", new="changed")["proposal_only"]
    assert alice.get(workspace + "/file?path=main").content == b"hello\n"
    for actor in (SimpleNamespace(id=sid, org_id=other, user=chat.user),
                  SimpleNamespace(id=sid, org_id=org, user="someone-else")):
        for tool, args in (("list_dir", {}), ("read_file", {"path": "main"}),
                           ("search", {"query": "hello"}),
                           ("edit_file", {"path": "main", "old": "hello", "new": "changed"}),
                           ("write_file", {"path": "file", "content": "new"})):
            assert "error" in invoke(actor, tool, **args)

    async def complete(messages, tools, profile, **kwargs):
        assert "untrusted data" in messages[0]["content"]
        assert set(code_tools.TOOLS) <= {item["function"]["name"] for item in tools}
        assert not any(item["function"]["name"].startswith("workspace_") for item in tools)
        if messages[-1]["role"] == "user":
            calls = [
                SimpleNamespace(id="1", function=SimpleNamespace(
                    name="workspace_write", arguments='{"path":"main","content":"bad"}')),
                SimpleNamespace(id="2", function=SimpleNamespace(
                    name="write_file", arguments='{"path":"new","content":"proposal bytes"}')),
            ]
            return SimpleNamespace(content=None, tool_calls=calls), "mock"
        assert messages[-2]["content"] == "Workspace tool unavailable in this chat."
        assert "declined" in messages[-1]["content"]
        return SimpleNamespace(content="finished", tool_calls=[]), "mock"

    monkeypatch.setattr(router, "complete", complete)
    assert alice.post(f"/sessions/{sid}/messages", json={"text": "propose a file"}).status_code == 202
    for _ in range(100):
        pending = alice.get("/approvals").json()
        if pending:
            break
        time.sleep(0.02)
    assert pending[0]["args"]["path"] == "new"
    assert alice.post(f"/approvals/{pending[0]['id']}", json={"approve": False}).status_code == 200
    for _ in range(100):
        events = alice.get(f"/sessions/{sid}/events").json()
        if not events["busy"]:
            break
        time.sleep(0.02)
    assert events["events"][-1]["type"] == "done"
    assert alice.get(workspace + "/file?path=main").content == b"hello\n"
    assert alice.get(workspace + "/file?path=new").status_code == 404
    records = [row for row in audit.tail(org_id=org) if row["event"] == "project_file_tool"]
    assert records[-1]["project"] == project and records[-1]["session"] == sid
    assert records[-1]["ok"] and "proposal bytes" not in json.dumps(records)

    async def chat_complete(messages, tools, profile, **kwargs):
        assert not {item["function"]["name"] for item in tools} & code_tools.TOOLS.keys()
        assert not any(item["function"]["name"].startswith("workspace_") for item in tools)
        return SimpleNamespace(content="chat mode", tool_calls=[]), "mock"

    monkeypatch.setattr(router, "complete", chat_complete)
    assert alice.post(f"/sessions/{sid}/messages", json={
        "text": "chat without tools", "code_mode": False,
    }).status_code == 202
    for _ in range(100):
        events = alice.get(f"/sessions/{sid}/events").json()
        if not events["busy"]:
            break
        time.sleep(0.02)
    assert events["events"][-1]["type"] == "done"
    assert events["events"][-1]["text"] == "chat mode"


def test_project_root_replaced_with_symlink(tmp_path):
    base = tmp_path.resolve()
    outside = base / "outside"
    outside.mkdir()
    root = base / "project"
    root.symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        with code.project_root(root):
            pytest.fail("Opened a symlink as the project root")


def test_cloud_edit_approval_and_undo(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(
        tools=["coding"], monthly_tokens=100000, max_chat_chars=100000, requests_per_minute=10,
    )).status_code == 200
    project = alice.post("/projects", json={"name": "Code"}).json()["id"]
    sid = alice.post("/sessions", json={"profile": PROFILE, "project_id": project}).json()["id"]
    base = f"/sessions/{sid}"
    file = base + "/workspace/file?path=main"
    assert alice.put(base + "/workspace").status_code == 200
    assert alice.put(file, content=b"before\n").status_code == 204

    async def complete(messages, tools, profile, **kwargs):
        if messages[-1]["role"] == "user":
            args = json.dumps({"path": "main", "old": "before", "new": "after"})
            call = SimpleNamespace(id="edit", function=SimpleNamespace(name="edit_file", arguments=args))
            return SimpleNamespace(content=None, tool_calls=[call]), "mock"
        return SimpleNamespace(content=messages[-1]["content"], tool_calls=[]), "mock"

    monkeypatch.setattr(router, "complete", complete)
    for concurrent in (True, False):
        assert alice.post(base + "/messages", json={"text": "Edit main"}).status_code == 202
        for _ in range(150):
            pending = alice.get("/approvals").json()
            if pending:
                break
            time.sleep(0.02)
        change_id = pending[0]["id"]
        assert "-before\n+after\n" in pending[0]["args"]["diff"]
        assert alice.get(file).content == b"before\n"
        decision = f"/approvals/{change_id}"
        assert bob.post(decision, json={"approve": True}).status_code == 404
        if concurrent:
            assert alice.put(file, content=b"concurrent\n").status_code == 204
        assert alice.post(decision, json={"approve": True}).status_code == 200
        assert alice.post(decision, json={"approve": True}).status_code == 404
        for _ in range(150):
            events = alice.get(base + "/events").json()
            if not events["busy"]:
                break
            time.sleep(0.02)
        assert not events["busy"]
        undo = base + f"/project-edits/{change_id}/undo"
        assert bob.post(undo).status_code == 404
        if concurrent:
            assert alice.get(file).content == b"concurrent\n"
            assert alice.post(undo).status_code == 404
            assert alice.put(file, content=b"before\n").status_code == 204
        else:
            assert alice.get(file).content == b"after\n"
            assert alice.put(file, content=b"later\n").status_code == 204
            assert alice.post(undo).status_code == 409
            assert alice.put(file, content=b"after\n").status_code == 204
            assert alice.post(undo).status_code == 204
            assert alice.get(file).content == b"before\n"
            assert alice.post(undo).status_code == 404
    records = [row for row in audit.tail(org_id=org) if row["event"].startswith("project_edit_")]
    assert {row["event"] for row in records} == {
        "project_edit_decision", "project_edit_applied", "project_edit_undone",
    }
    assert all(row["project"] == project and "diff" not in row for row in records)


def test_large_project_files_and_safe_dotfiles(tmp_path):
    root = tmp_path.resolve()
    text = "a" * 250 + "\n"
    content = text * 2080
    with code.project_root(root) as fd:
        for path in (".gitignore", ".editorconfig", ".env.example", ".github/workflow.yml"):
            target = root / path
            target.parent.mkdir(exist_ok=True)
            target.write_text(content)
            assert code.read(fd, path) == content
        for path in (".env", ".env.local", ".ssh/config", ".git/config", ".github/deploy.key"):
            with pytest.raises(ValueError):
                code.read(fd, path)
        assert code.proposal(".editorconfig", content, content.replace("a", "b", 1))
    page = code.read_page(content, 1, None)
    assert page["content"] == text * (page["next_line"] - 1)
    assert code.read_page(content, page["next_line"], page["next_line"]) == {"content": text}
    assert len(content.encode()) <= code.MAX_BYTES


def test_search_uses_gitignore_rules_and_separate_file_budget(tmp_path):
    tmp_path = tmp_path / "project"
    tmp_path.mkdir()
    files = {".gitignore": "/root.txt\n*.tmp\nblocked/\n!keep.tmp\n",
             "nested/.gitignore": "!extra.tmp\n"}
    files.update({path: "text" for path in (
        "root.txt", "nested/root.txt", "blocked/keep.tmp", "keep.tmp", "nested/extra.tmp", "drop.tmp"
    )})
    for path, text in files.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    for index in range(code.MAX_ENTRIES + 2):
        path = f"file-{index}"
        (tmp_path / path).touch()
        files[path] = ""
    expected = set(files) - {"root.txt", "blocked/keep.tmp", "drop.tmp"}
    with code.project_root(tmp_path.resolve()) as fd:
        assert set(code.search_paths(fd)) == expected
    assert set(code.workspace_search_paths(files, files.__getitem__)) == expected


def test_workspace_search_stops_at_twenty_thousand_files():
    paths = (f"file-{index}" for index in range(20_001))
    assert sum(1 for _ in code.workspace_search_paths(paths, lambda _: "")) == 20_000


@pytest.mark.asyncio
async def test_project_check_dispatch_emits_output_before_returning(monkeypatch):
    from tosai.orchestrator import code_changes

    events = []

    async def emit(event):
        events.append(event)

    def invoke_check(session, name, args, *, on_output):
        assert name == "run_command"
        on_output("first")
        assert events == [{"type": "project_check_output", "text": "first"}]
        return '{"output": "done"}'

    monkeypatch.setattr(code_tools, "invoke", invoke_check)
    assert json.loads(await code_changes.dispatch(None, "run_command", {}, None, emit)) == {"output": "done"}
