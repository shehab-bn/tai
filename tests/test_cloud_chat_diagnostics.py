import asyncio
import json
import time
from contextlib import closing
from types import SimpleNamespace

import asyncssh
import pytest
from cryptography.fernet import Fernet

from tosai.core.tenancy import connect
from tosai.orchestrator import client_host_keys, router
from tosai.servers import client_limits, client_ssh
from tosai.servers.cloud_operations import TOOL
from test_client_credentials import KEY
from test_client_servers import PATH, SERVER, enable_servers, tenants  # noqa: F401
from test_model_catalog import PROFILE
from test_plans import plan


def wait_for(read):
    for _ in range(200):
        if result := read():
            return result
        time.sleep(0.01)
    pytest.fail("Expected chat state was not observed")


def enable_ssh(monkeypatch):
    monkeypatch.setenv("TOSAI_CLIENT_SSH_ENABLED", "1")
    monkeypatch.setenv("TOSAI_CLIENT_SSH_BLOCKED_CIDRS", "192.0.2.0/24")


def pin_and_generate(monkeypatch, org, client, server):
    key = asyncssh.generate_private_key("ssh-ed25519")
    monkeypatch.setenv("TOSAI_SSH_MASTER_KEY", Fernet.generate_key().decode())
    with closing(connect()) as con, con:
        client_host_keys.setup_pins(con)
        con.execute("INSERT INTO client_host_keys VALUES (?, ?, ?, ?, 1)",
                    (org, server, key.export_public_key(), key.get_fingerprint()))
    assert client.post(f"{KEY}/generate").status_code == 200


@pytest.mark.parametrize("operation", ["uptime", "service_restart"])
def test_chat_approval_and_audit_export(tenants, monkeypatch, operation):
    a, b, alice, bob, platform, _ = tenants
    enable_servers(tenants, monkeypatch)
    assert platform.put("/admin/plans/servers", json=plan(
        max_servers=1, tools=["own-server"], requests_per_minute=10,
    )).status_code == 200
    server = alice.post(PATH, json=SERVER).json()["id"]
    pin_and_generate(monkeypatch, a, alice, server)
    arguments = {"server_id": server, "operation": operation}
    command = ("uptime",)
    if operation == "service_restart":
        arguments["service"] = "nginx.service"
        command = ("systemctl", "restart", "--", "nginx.service")
        endpoint = f"{PATH}/{server}/restart-services"
        assert alice.put(endpoint, json={"services": ["nginx.service"]}).status_code == 200
    executed = []
    replies = []
    enabled = False

    async def execute(org, sid, command, *, before_restart=None):
        if before_restart:
            before_restart()
        executed.append((org, str(sid), command))
        return "synthetic diagnostic output"

    async def complete(messages, tools, profile, **kwargs):
        assert [tool["function"]["name"] for tool in tools] == ([TOOL] if enabled else [])
        if messages[-1]["role"] == "user":
            call = SimpleNamespace(id="diagnostic", function=SimpleNamespace(
                name=TOOL, arguments=json.dumps(arguments),
            ))
            return SimpleNamespace(content=None, tool_calls=[call]), "fake"
        replies.append(messages[-1]["content"])
        return SimpleNamespace(content="finished", tool_calls=[]), "fake"

    monkeypatch.setattr(client_ssh, "execute", execute)
    monkeypatch.setattr(router, "complete", complete)
    monkeypatch.delenv("TOSAI_CLIENT_SSH_ENABLED", raising=False)

    def send(client):
        sid = client.post("/sessions", json={"profile": PROFILE}).json()["id"]
        url = f"/sessions/{sid}"
        assert client.post(f"{url}/messages", json={"text": "uptime"}).status_code == 202
        return url

    def finish(client, url):
        wait_for(lambda: not client.get(f"{url}/events").json()["busy"])

    finish(alice, send(alice))
    assert replies[-1] == "Server diagnostics are unavailable in this chat."
    assert alice.get("/approvals").json() == []
    assert not executed
    enable_ssh(monkeypatch)
    enabled = True

    finish(bob, send(bob))
    assert replies[-1] == "Server not found."
    assert bob.get("/approvals").json() == []
    for accept in (False, True):
        url = send(alice)
        req, = wait_for(lambda: alice.get("/approvals").json())
        assert req["args"] == {"org_id": a, "server_id": server, "operation": operation, "command": " ".join(command)}
        endpoint = f"/approvals/{req['id']}"
        assert not executed
        assert bob.post(endpoint, json={"approve": True}).status_code == 404
        assert alice.post(endpoint, json={"approve": accept}).status_code == 200
        assert alice.post(endpoint, json={"approve": True}).status_code == 404
        finish(alice, url)

    if operation == "service_restart":
        url = send(alice)
        req, = wait_for(lambda: alice.get("/approvals").json())
        assert alice.put(f"{PATH}/{server}/restart-services", json={"services": []}).status_code == 200
        assert alice.post(f"/approvals/{req['id']}", json={"approve": True}).status_code == 200
        finish(alice, url)
        assert "not allowlisted" in replies[-1]

    assert executed == [(a, server, command)]
    own = alice.get("/audit?export=true").json()
    other = bob.get("/audit?export=true").json()
    assert own["chain_ok"] and other["chain_ok"]
    records = [entry for entry in own["records"] if entry["event"] == "exec"]
    assert len(records) == 1
    assert records[0]["server"] == server and records[0]["command"] == " ".join(command)
    assert server not in json.dumps(other)
    assert "synthetic diagnostic output" not in json.dumps(own)


def test_discovery_budget_is_scoped_and_counts_failed_probes(tenants, monkeypatch):
    _, _, alice, bob, _, _ = tenants
    enable_servers(tenants, monkeypatch)
    enable_ssh(monkeypatch)
    calls = []

    async def probe(host, port):
        calls.append((host, port))
        raise TimeoutError

    monkeypatch.setattr(client_host_keys, "discover_host_key", probe)
    for client, attempts in ((alice, 11), (bob, 1)):
        server = client.post(PATH, json=SERVER).json()["id"]
        for index in range(attempts):
            response = client.post(f"{PATH}/{server}/host-key/discover")
            assert response.status_code == (502 if index < 10 else 429)
    assert len(calls) == 11


@pytest.mark.asyncio
async def test_transport_applies_plan_limits_and_releases_failed_slot(tenants, monkeypatch):
    a, b, alice, _, platform, _ = tenants
    enable_servers(tenants, monkeypatch)
    enable_ssh(monkeypatch)
    assert platform.put("/admin/plans/servers", json=plan(
        max_servers=1, tools=["own-server"], server_commands_per_hour=2,
        server_timeout_seconds=2, server_output_bytes=256,
    )).status_code == 200
    server = alice.post(PATH, json=SERVER).json()["id"]
    pin_and_generate(monkeypatch, a, alice, server)
    started, release = asyncio.Event(), asyncio.Event()

    async def run(*args):
        assert args[-2:] == (2, 256)
        started.set()
        await release.wait()
        raise RuntimeError("simulated connection failure")

    monkeypatch.setattr(client_ssh, "_run", run)
    first = asyncio.create_task(client_ssh.execute(a, server, ("uptime",)))
    await asyncio.wait_for(started.wait(), 2)
    try:
        with pytest.raises(client_limits.LimitReached, match="concurrent"):
            await client_ssh.execute(a, server, ("uptime",))
        with client_limits.reserve(b, "command", 1, 1):
            pass
    finally:
        release.set()
        with pytest.raises(RuntimeError, match="simulated connection"):
            await first
    with pytest.raises(RuntimeError, match="simulated connection"):
        await client_ssh.execute(a, server, ("uptime",))
    with pytest.raises(client_limits.LimitReached, match="Hourly"):
        await client_ssh.execute(a, server, ("uptime",))
