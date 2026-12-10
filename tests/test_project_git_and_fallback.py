import asyncio
import json
import os
import shutil
import subprocess
import sys

import pytest

from tosai.orchestrator import code_changes, code_tools, project_commands, state, workspace_runner


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "project"
    root.mkdir()
    monkeypatch.setenv("TOSAI_PROJECT_ROOTS", str(root))
    with state._db() as con:
        state.project_tables(con)
        con.execute("INSERT INTO api_projects VALUES (?, ?, ?, ?, ?)",
                    ("p", state.STAFF_ORG, "staff", "Project", str(root)))
    chat = state.ChatSession("project-chat", "staff", "admin", "default", [], state.STAFF_ORG)
    state.create(chat, "p")
    return root, chat


@pytest.mark.parametrize("operation", ["rename", "copy"])
def test_git_inspection_withholds_moved_protected_content(project, tmp_path, operation):
    root, chat = project

    def git(*args):
        subprocess.run(["/usr/bin/git", *args], cwd=root, check=True, capture_output=True,
                       env={"HOME": str(tmp_path), "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1"})

    def commit():
        git("add", "-A")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "commit", "-qm", "fixture")

    git("init", "-q")
    source = root / "credentials-fixture.txt"
    source.write_text("synthetic protected content")
    (root / "public.txt").write_text("original public content")
    commit()
    move = os.rename if operation == "rename" else shutil.copyfile
    move(source, root / "public.txt")
    assert "error" in json.loads(code_tools.invoke(chat, "git_diff", {}))
    commit()
    assert "error" in json.loads(code_tools.invoke(chat, "git_log", {}))
    assert {tool["function"]["name"] for tool in code_tools.definitions() if tool["function"]["name"].startswith("git_")} == {"git_status"}


def test_no_sandbox_never_reads_snapshot_or_requests_host_approval(project, monkeypatch):
    _, chat = project
    monkeypatch.setattr(workspace_runner, "configuration", lambda: None)

    def forbidden(*args, **kwargs):
        pytest.fail("Disabled execution path was reached")

    monkeypatch.setattr(project_commands, "_staff_snapshot", forbidden)
    monkeypatch.setattr(workspace_runner, "execute", forbidden)
    events = []

    async def emit(event):
        events.append(event)

    result = asyncio.run(code_changes.dispatch(chat, "run_command", {"argv": ["npm", "test"]},
                                               forbidden, emit))
    assert events == [{"type": "project_check_notice", "text": project_commands.SANDBOX_MISSING}]
    assert json.loads(result) == {"error": "Sandbox not set up. Run tosai sandbox setup on the runner host."}


@pytest.mark.skipif(sys.platform != "darwin", reason="Git metadata inspection uses macOS Seatbelt")
def test_git_status_only_reports_visible_tracked_names(project, tmp_path):
    root, chat = project

    def git(*args):
        subprocess.run(["/usr/bin/git", *args], cwd=root, check=True, capture_output=True,
                       env={"HOME": str(tmp_path), "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1"})

    git("init", "-q")
    for name in ("old.txt", "deleted.txt", "changed.txt", "credentials-fixture.txt"):
        (root / name).write_text(f"fixture {name}")
    git("add", "-A")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", "fixture")
    git("mv", "old.txt", "new.txt")
    (root / "added.txt").write_text("staged addition")
    git("add", "added.txt")
    assert json.loads(code_tools.invoke(chat, "git_status", {}))["added"] == ["added.txt"]
    git("mv", "credentials-fixture.txt", "public.txt")
    (root / "deleted.txt").unlink()
    (root / "changed.txt").write_text("synthetic patch must not appear")
    (root / "untracked.txt").touch()
    response = code_tools.invoke(chat, "git_status", {})
    result = json.loads(response)
    assert result["renamed"] == [{"from": "old.txt", "to": "new.txt"}]
    assert result["changed"] == ["changed.txt"]
    assert result["deleted"] == ["deleted.txt"]
    assert result["added"] == []
    assert "Changes history" in result["details"]
    for excluded in ("credentials", "public.txt", "untracked.txt", "synthetic patch"):
        assert excluded not in response

    # A loose object redirected outside the Git metadata directory must fail closed.
    oid = subprocess.check_output(["/usr/bin/git", "rev-parse", "HEAD"], cwd=root,
                                  env={"HOME": str(tmp_path), "PATH": os.defpath,
                                       "GIT_CONFIG_NOSYSTEM": "1"}).decode().strip()
    obj = root / ".git" / "objects" / oid[:2] / oid[2:]
    outside = tmp_path / "credentials-synthetic-object"
    obj.rename(outside)
    obj.symlink_to(outside)
    assert "error" in json.loads(code_tools.invoke(chat, "git_status", {}))
