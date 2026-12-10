from contextlib import closing
from itertools import count
from uuid import UUID

import asyncssh
import pytest
from cryptography.fernet import Fernet

from tosai.core import approval, audit
from tosai.core.tenancy import connect
from tosai.orchestrator import client_host_keys
from tosai.servers import client_ssh
from tosai.servers.cloud_operations import TOOL, Diagnostic, RestartOutcomeUnknown, approval_args, run_diagnostic
from test_client_credentials import KEY
from test_org_isolation import EMAIL
from test_client_servers import PATH, SERVER, enable_servers, tenants  # noqa: F401


@pytest.mark.asyncio
async def test_approved_ssh_diagnostic_uses_org_key_and_pin(tenants, monkeypatch):
    a, b, alice, bob, _, _ = tenants
    enable_servers(tenants, monkeypatch)
    monkeypatch.setenv("TOSAI_CLIENT_SSH_ENABLED", "1")
    monkeypatch.setenv("TOSAI_CLIENT_SSH_BLOCKED_CIDRS", "9.9.9.0/24")
    monkeypatch.setenv("TOSAI_SSH_MASTER_KEY", Fernet.generate_key().decode())
    server = alice.post(PATH, json=SERVER).json()
    assert bob.post(PATH, json=SERVER).status_code == 201
    public_a = asyncssh.import_public_key(alice.post(f"{KEY}/generate").json()["public_key"])
    public_b = asyncssh.import_public_key(bob.post(f"{KEY}/generate").json()["public_key"])
    sid = UUID(server["id"])
    key = asyncssh.generate_private_key("ssh-ed25519")
    authenticated, commands, dials = [], [], []
    stall_restart = True

    class FakeServer(asyncssh.SSHServer):
        def begin_auth(self, username):
            assert username == SERVER["username"]
            return True

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, candidate):
            authenticated.append(candidate)
            return candidate == public_a

    async def process(channel):
        commands.append(channel.command)
        if channel.command.startswith("systemctl restart "):
            if not stall_restart:
                channel.exit(0)
            return
        channel.stdout.write("synthetic uptime\n")
        channel.exit(0)

    approvals = count()

    def approved(org=a):
        return approval.mint(TOOL, approval_args(org, sid, Diagnostic.UPTIME), f"reviewer-{next(approvals)}", "admin")

    real_connect = asyncssh.connect
    real_probe = asyncssh.get_server_host_key

    def fixture_endpoint(host, port):
        dials.append((host, port))
        assert (host, port) == (SERVER["host"], SERVER["port"])
        return "127.0.0.1", endpoint.get_port()

    def fixture_connect(host, port, **kwargs):
        return real_connect(*fixture_endpoint(host, port), **kwargs)

    async def fixture_probe(host, port, **kwargs):
        return await real_probe(*fixture_endpoint(host, port), **kwargs)

    monkeypatch.setattr(asyncssh, "connect", fixture_connect)
    monkeypatch.setattr(asyncssh, "get_server_host_key", fixture_probe)

    with pytest.raises(PermissionError, match="confirmed host key"):
        await run_diagnostic(a, sid, Diagnostic.UPTIME, approved())
    with pytest.raises(PermissionError, match="Server not found"):
        await run_diagnostic(b, sid, Diagnostic.UPTIME, approved(b))
    with pytest.raises(PermissionError):
        await run_diagnostic(a, sid, Diagnostic.UPTIME, None)
    assert not dials

    endpoint = await asyncssh.listen("127.0.0.1", 0, config=None, gss_host=None,
                                     server_factory=FakeServer, server_host_keys=[key],
                                     process_factory=process)
    async with endpoint:
        observed = await client_host_keys.discover_host_key(SERVER["host"], SERVER["port"])
        assert observed.get_fingerprint() == key.get_fingerprint()
        assert not authenticated
        with closing(connect()) as con, con:
            client_host_keys.setup_pins(con)
            con.execute("INSERT INTO client_host_keys VALUES (?, ?, ?, ?, 1)",
                        (a, str(sid), observed.export_public_key(), observed.get_fingerprint()))
        monkeypatch.setenv("TOSAI_CLIENT_SSH_BLOCKED_CIDRS", "8.8.8.0/24")
        with pytest.raises(PermissionError, match="destination is blocked"):
            await run_diagnostic(a, sid, Diagnostic.UPTIME, approved())
        assert len(dials) == 1
        monkeypatch.setenv("TOSAI_CLIENT_SSH_BLOCKED_CIDRS", "9.9.9.0/24")
        assert await run_diagnostic(a, sid, Diagnostic.UPTIME, approved()) == "synthetic uptime\n"
        assert authenticated and all(candidate == public_a and candidate != public_b for candidate in authenticated)
        assert commands == ["uptime"]
        monkeypatch.setattr(client_ssh, "OUTPUT_LIMIT", 8)
        with pytest.raises(RuntimeError, match="output exceeded"):
            await run_diagnostic(a, sid, Diagnostic.UPTIME, approved())
        assert alice.delete(KEY).status_code == 200
        with pytest.raises(PermissionError, match="organization credential"):
            await run_diagnostic(a, sid, Diagnostic.UPTIME, approved())

    service = "nginx.service"
    operation = Diagnostic.SERVICE_RESTART
    assert alice.put(f"{PATH}/{sid}/restart-services", json={"services": [service]}).status_code == 200
    args = approval_args(a, sid, operation, service)

    endpoint = await asyncssh.listen("127.0.0.1", 0, config=None, gss_host=None,
                                     server_factory=FakeServer, process_factory=process,
                                     server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")])
    async with endpoint:
        regenerated = alice.post(f"{KEY}/generate")
        assert regenerated.status_code == 200
        public_a = asyncssh.import_public_key(regenerated.json()["public_key"])
        previous_auth = list(authenticated)
        with pytest.raises(PermissionError, match="does not match the confirmed key"):
            await run_diagnostic(a, sid, Diagnostic.UPTIME, approved())
        with pytest.raises(PermissionError, match="does not match the confirmed key"):
            await run_diagnostic(a, sid, operation, approval.mint(TOOL, args, EMAIL, "admin"), service=service)
        assert authenticated == previous_auth
        assert commands == ["uptime", "uptime"]
    endpoint = await asyncssh.listen("127.0.0.1", 0, config=None, gss_host=None,
                                     server_factory=FakeServer, server_host_keys=[key],
                                     process_factory=process)
    async with endpoint:
        with pytest.raises(PermissionError, match="Unsupported diagnostic command"):
            await client_ssh.execute(a, sid, ("systemctl", "restart", "--", service))
        ineligible = approval.mint(TOOL, args, "only-b@example.com", "admin")
        with pytest.raises(PermissionError, match="no longer eligible"):
            await run_diagnostic(a, sid, operation, ineligible, service=service)
        token = approval.mint(TOOL, args, EMAIL, "admin")
        with pytest.raises(PermissionError, match="different action"):
            await run_diagnostic(a, sid, operation, token, service="other.service")
        monkeypatch.setattr(client_ssh, "TIMEOUT", 1)
        with pytest.raises(RestartOutcomeUnknown, match="fresh approval"):
            await run_diagnostic(a, sid, operation, token, service=service)
        assert commands[-1] == "systemctl restart -- nginx.service"
        with pytest.raises(PermissionError):
            await run_diagnostic(a, sid, operation, token, service=service)
        assert commands.count("systemctl restart -- nginx.service") == 1
        assert any(row["event"] == "unknown" for row in audit.tail(org_id=a))
        stall_restart = False
        fresh = approval.mint(TOOL, args, EMAIL, "admin")
        assert await run_diagnostic(a, sid, operation, fresh, service=service) == "Service restart completed."
        assert commands.count("systemctl restart -- nginx.service") == 2

    assert "synthetic uptime" not in str(audit.tail(org_id=a))
    assert any(row["event"] == "exec" for row in audit.tail(org_id=a))
    assert not any(row["event"] == "exec" for row in audit.tail(org_id=b))


@pytest.mark.asyncio
async def test_missing_pinned_host_key_type_reports_mismatch():
    pinned_key = asyncssh.generate_private_key("ssh-ed25519").convert_to_public()
    offered_key = asyncssh.generate_private_key("ecdsa-sha2-nistp256")
    client_key = asyncssh.generate_private_key("ssh-ed25519")
    async with asyncssh.listen(
        "127.0.0.1", 0, config=None, gss_host=None, server_host_keys=[offered_key],
    ) as endpoint:
        with pytest.raises(PermissionError, match="^Server host key does not match the confirmed key$"):
            await client_ssh._run(
                "127.0.0.1", endpoint.get_port(), "test", client_key, pinned_key,
                ("uptime",), 5, 1024,
            )


@pytest.mark.asyncio
async def test_unrelated_key_exchange_failure_reports_connection_error(monkeypatch):
    def fail_connect(*args, **kwargs):
        raise asyncssh.KeyExchangeFailed("No matching key exchange algorithm found")

    monkeypatch.setattr(asyncssh, "connect", fail_connect)
    with pytest.raises(RuntimeError, match="SSH diagnostic connection failed"):
        await client_ssh._run("127.0.0.1", 22, "test", None, None, ("uptime",), 5, 1024)
