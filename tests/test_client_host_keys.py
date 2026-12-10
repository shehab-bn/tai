import asyncssh

from tosai.orchestrator import client_host_keys
from test_client_servers import PATH, SERVER, enable_servers, tenants  # noqa: F401


def test_host_key_confirmation_and_change(tenants, monkeypatch):
    _, _, alice, bob, _, _ = tenants
    enable_servers(tenants, monkeypatch)
    server = alice.post(PATH, json=SERVER).json()
    url = f"{PATH}/{server['id']}/host-key"
    first = asyncssh.generate_private_key("ssh-ed25519")
    second = asyncssh.generate_private_key("ssh-ed25519")
    observed = iter((first, second))
    calls = []

    async def probe(host, port):
        calls.append((host, port))
        return next(observed)

    monkeypatch.delenv("TOSAI_CLIENT_SSH_ENABLED", raising=False)
    assert alice.post(f"{url}/discover").status_code == 403
    monkeypatch.setenv("TOSAI_CLIENT_SSH_ENABLED", "1")
    monkeypatch.setenv("TOSAI_CLIENT_SSH_BLOCKED_CIDRS", "192.0.2.0/24")
    monkeypatch.setattr(client_host_keys, "discover_host_key", probe)
    expected = {"fingerprint": first.get_fingerprint()}
    assert alice.post(f"{url}/confirm", json=expected).status_code == 409
    assert bob.post(f"{url}/discover").status_code == 404
    assert bob.post(f"{url}/confirm", json=expected).status_code == 404
    assert calls == []
    assert alice.post(f"{url}/discover").json() == {**expected, "confirmed": False}
    assert alice.post(f"{url}/confirm", json={"fingerprint": second.get_fingerprint()}).status_code == 409
    assert alice.post(f"{url}/confirm", json=expected).json() == {**expected, "confirmed": True}
    assert alice.post(f"{url}/discover").status_code == 409
    assert calls == [(SERVER["host"], SERVER["port"])] * 2
    assert alice.delete(f"{PATH}/{server['id']}").status_code == 200
