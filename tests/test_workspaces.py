import json
from io import BytesIO
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from fastapi.testclient import TestClient

from tosai.orchestrator import api, workspace_archive, workspaces
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


@pytest.fixture
def workspace_clients(tenants, monkeypatch):
    a, b, alice, bob, platform, _ = tenants
    setup_plan(platform, a, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(
        tools=["coding"], max_workspaces=1, workspace_bytes=80, workspace_idle_days=1,
    )).status_code == 200
    assert platform.put(f"/admin/orgs/{b}/plan", json={"plan": "starter"}).status_code == 200
    return alice, bob, platform


def endpoint(client):
    reply = client.post("/sessions", json={"profile": PROFILE})
    assert reply.status_code == 200
    return f"/sessions/{reply.json()['id']}/workspace"


def test_workspace_endpoints_enforce_org_scope_and_cookie_write_header(workspace_clients):
    alice, bob, platform = workspace_clients
    url = endpoint(alice)
    assert alice.put(url, headers={"X-TosAI": "0"}).status_code == 403
    assert alice.get("/me").json()["coding"] is True
    assert alice.put(url).status_code == 200
    assert bob.put(endpoint(bob)).status_code == 200
    operations = [
        ("PUT", ""), ("GET", ""), ("GET", "/file?path=main.py"),
        ("PUT", "/file?path=main.py"), ("DELETE", "/file?path=main.py"),
        ("GET", "/diff?path=main.py"), ("PUT", "/archive"), ("GET", "/archive"),
    ]
    anonymous = TestClient(api.app)
    try:
        for method, path in operations:
            for client, status in [(bob, 404), (platform, 404), (anonymous, 401)]:
                assert client.request(method, url + path).status_code == status
            if method != "GET":
                assert alice.request(method, url + path, headers={"X-TosAI": "0"}).status_code == 403
    finally:
        anonymous.close()


def test_zip_edit_diff_and_expiration(workspace_clients, monkeypatch):
    alice, _, _ = workspace_clients
    url, other = endpoint(alice), endpoint(alice)
    assert alice.put(url).status_code == 200
    assert alice.put(other).status_code == 409
    assert alice.put(url + "/archive", content=workspace_archive.pack({"src/main.py": b"before\n"})).status_code == 204
    file = url + "/file?path=src/main.py"
    assert alice.get(file).content == b"before\n"
    assert alice.put(file, content=b"x" * 80).status_code == 413
    assert alice.put(file, content=b"after\n").status_code == 204
    assert "-before\n+after\n" in alice.get(url + "/diff?path=src/main.py").json()["diff"]
    exported = alice.get(url + "/archive")
    assert exported.headers["cache-control"] == "no-store"
    assert workspace_archive.unpack(exported.content, 80) == {"src/main.py": b"after\n"}
    assert alice.delete(file).status_code == 204
    assert alice.get(file).status_code == 404
    assert "-before" in alice.get(url + "/diff?path=src/main.py").json()["diff"]
    future = workspaces.time.time() + 25 * workspaces.HOUR
    monkeypatch.setattr(workspaces, "time", type("Clock", (), {"time": staticmethod(lambda: future)}))
    workspaces.prune()
    assert alice.get(url).status_code == 404
    assert alice.put(other).status_code == 200
    assert alice.get(other).json() == []


@pytest.mark.parametrize("name, mode, size", [
    ("../outside", stat.S_IFREG, 1),
    ("/absolute", stat.S_IFREG, 1),
    ("dir\\escape", stat.S_IFREG, 1),
    ("link", stat.S_IFLNK, 1),
    ("oversized", stat.S_IFREG, 41),
])
def test_unsafe_zip_leaves_workspace_unchanged(workspace_clients, name, mode, size):
    alice, _, _ = workspace_clients
    url = endpoint(alice)
    assert alice.put(url).status_code == 200
    assert alice.put(url + "/file?path=keep", content=b"safe").status_code == 204
    assert alice.put(url + "/file", params={"path": "../outside"}, content=b"x").status_code == 422
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        entry = ZipInfo(name)
        entry.create_system = 3
        entry.external_attr = (mode | 0o600) << 16
        archive.writestr(entry, b"x" * size, compress_type=ZIP_DEFLATED)
    assert alice.put(url + "/archive", content=buffer.getvalue()).status_code == 422
    assert alice.get(url + "/file?path=keep").content == b"safe"


def test_plan_without_coding_cannot_create_workspace(tenants):
    _, _, alice, _, _, _ = tenants
    sid = alice.post("/sessions", json={}).json()["id"]
    assert alice.put(f"/sessions/{sid}/workspace").status_code == 403


def test_revoking_coding_plan_blocks_existing_workspace(workspace_clients):
    alice, _, platform = workspace_clients
    url = endpoint(alice)
    assert alice.put(url).status_code == 200
    assert alice.put(url + "/file?path=main.py", content=b"private").status_code == 204
    assert platform.put("/admin/plans/starter", json=plan()).status_code == 200
    assert "coding" not in alice.get("/me").json()
    assert alice.get(url + "/file?path=main.py").status_code == 403
    assert alice.get(url + "/archive").status_code == 403


@pytest.mark.parametrize("execute", [False, True], ids=["files-only", "local-runtime"])
def test_model_file_tools_use_the_current_chat_and_plan(workspace_clients, monkeypatch, execute):
    import os
    import time
    from types import SimpleNamespace

    from tosai.orchestrator import agent, router, state, workspace_tools

    alice, bob, platform = workspace_clients
    own, other = endpoint(alice), endpoint(bob)
    for client, url in [(alice, own), (bob, other)]:
        assert client.put(url).status_code == 200
    assert bob.put(other + "/file", params={"path": "private"}, content=b"bob-only").status_code == 204
    sid = own.split("/")[2]
    origins = []
    if execute:
        if not os.environ.get("TOSAI_TEST_WORKSPACE_DOCKER"):
            pytest.skip("requires an offline local Docker image")
        assert workspace_tools.workspace_runner.configuration() is not None
    else:
        monkeypatch.setattr(workspace_tools.workspace_runner, "configuration", lambda: None)

    def forbidden(*args, **kwargs):
        pytest.fail("Workspace chat reached staff tools")

    async def complete(messages, tools, profile, **kwargs):
        origins.append(kwargs["identity"])
        expected = {
            "workspace_list", "workspace_read", "workspace_write", "workspace_delete",
        }
        if execute:
            expected.add("workspace_run")
        assert {item["function"]["name"] for item in tools} == expected
        if messages[-1]["role"] == "user":
            requests = [
                ("workspace_read", {"path": "private"}),
                ("workspace_read", {"path": "../private"}),
                ("workspace_list", {"org_id": 99}),
                ("workspace_write", {"path": "main", "content": "hello"}),
                ("workspace_read", {"path": "main"}),
                ("workspace_write", {"path": "main", "content": "x" * 100}),
                ("workspace_run", {"script": "set -e; test ! -e private; cat main; echo temporary > main"}),
            ]
            calls = [SimpleNamespace(id=str(i), function=SimpleNamespace(name=name, arguments=json.dumps(args)))
                     for i, (name, args) in enumerate(requests)]
            return SimpleNamespace(content=None, tool_calls=calls), "mock"
        results = [json.loads(message["content"]) for message in messages[-7:-1]]
        assert ["error" in item for item in results] == [True, True, True, False, False, True]
        assert results[4] == {"content": "hello"}
        if execute:
            assert json.loads(messages[-1]["content"]) == {"exit_code": 0, "output": "hello"}
        else:
            assert messages[-1]["content"] == "Workspace tool unavailable in this chat."
        return SimpleNamespace(content="finished", tool_calls=[]), "mock"

    monkeypatch.setattr(agent, "server_config", forbidden)
    monkeypatch.setattr(router, "complete", complete)
    assert bob.post(f"/sessions/{sid}/messages", json={"text": "edit"}).status_code == 404
    assert alice.post(f"/sessions/{sid}/messages", json={"text": "edit"}).status_code == 202
    for _ in range(800 if execute else 100):
        events = alice.get(f"/sessions/{sid}/events").json()
        if not events["busy"]:
            break
        time.sleep(0.02)
    assert events["events"][-1]["type"] == "done"
    assert alice.get(own + "/file", params={"path": "main"}).content == b"hello"
    assert bob.get(other + "/file", params={"path": "private"}).content == b"bob-only"
    session = state.get(sid, origins[0][1], origins[0][0])
    assert workspace_tools.available(session)
    assert platform.put("/admin/plans/starter", json=plan(tools=[])).status_code == 200
    assert not workspace_tools.available(session)
    denied = workspace_tools.invoke(session, "workspace_write", {"path": "main", "content": "denied"})
    assert "unavailable" in json.loads(denied)["error"]


def test_workspace_run_uses_authenticated_org_and_current_plan(workspace_clients, monkeypatch):
    from tosai.orchestrator import state, workspace_tools

    alice, _, platform = workspace_clients
    who = alice.get("/me").json()
    url = endpoint(alice)
    assert alice.put(url).status_code == 200
    sid = url.split("/")[2]
    session = state.get(sid, who["user"], who["org_id"])
    calls = []

    def execute(files, quota, script, *, org_id, org_limit):
        calls.append((org_id, org_limit))
        return {"exit_code": 0}

    monkeypatch.setattr(workspace_tools.workspace_runner, "execute", execute)
    for limit in (3, 1):
        assert platform.put("/admin/plans/starter", json=plan(
            tools=["coding"], workspace_concurrency=limit,
        )).status_code == 200
        result = workspace_tools.invoke(session, "workspace_run", {"script": "true"})
        assert json.loads(result) == {"exit_code": 0}
    assert calls == [(who["org_id"], 3), (who["org_id"], 1)]
