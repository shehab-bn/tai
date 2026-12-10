from contextlib import closing

import asyncssh
from cryptography.fernet import Fernet

from tosai.core import audit
from tosai.core.tenancy import connect
from test_client_servers import PATH, SERVER, enable_servers, plan, tenants  # noqa: F401

KEY = "/client/server-key"


def test_org_key_lifecycle(tenants, monkeypatch):
    a, b, alice, bob, platform, _ = tenants
    enable_servers(tenants, monkeypatch)
    monkeypatch.delenv("TOSAI_SSH_MASTER_KEY", raising=False)
    assert alice.post(f"{KEY}/generate").status_code == 409
    server = alice.post(PATH, json=SERVER).json()
    assert alice.post(f"{KEY}/generate").status_code == 503
    assert platform.get(KEY).status_code == 403
    assert platform.post(f"{KEY}/generate").status_code == 403
    assert platform.delete(KEY).status_code == 403
    secret = Fernet.generate_key()
    monkeypatch.setenv("TOSAI_SSH_MASTER_KEY", secret.decode())
    public = alice.post(f"{KEY}/generate").json()["public_key"]
    assert alice.get(KEY).json() == {"public_key": public}
    assert alice.post(f"{KEY}/generate").status_code == 409
    assert bob.get(KEY, headers={"X-Org-ID": str(a)}).json() == {"public_key": None}
    assert bob.post(f"{KEY}/rotate").status_code == 409
    assert bob.delete(KEY).status_code == 404
    with closing(connect()) as con:
        (ciphertext,) = con.execute("SELECT ciphertext FROM client_server_keys WHERE org_id = ?", (a,)).fetchone()
        assert b"PRIVATE KEY" not in ciphertext
        key = asyncssh.import_private_key(Fernet(secret).decrypt(ciphertext))
        assert key.export_public_key().decode().strip() == public
    rotated = alice.post(f"{KEY}/rotate").json()["public_key"]
    assert rotated != public
    assert alice.delete(KEY).status_code == 200
    assert alice.get(KEY).json() == {"public_key": None}
    assert alice.post(f"{KEY}/generate").status_code == 200
    assert alice.delete(f"{PATH}/{server['id']}").status_code == 200
    assert alice.get(KEY).json() == {"public_key": None}
    assert public not in str(audit.tail(org_id=a))
    assert "PRIVATE KEY" not in str(audit.tail(org_id=a))
    assert not any("client_server_key" in row["event"] for row in audit.tail(org_id=b))


def test_removing_one_of_multiple_servers_deletes_only_its_org_key(tenants, monkeypatch):
    a, b, alice, bob, platform, _ = tenants
    enable_servers(tenants, monkeypatch)
    monkeypatch.setenv("TOSAI_SSH_MASTER_KEY", Fernet.generate_key().decode())
    assert platform.put("/admin/plans/servers", json=plan(max_servers=2, tools=["own-server"])).status_code == 200
    first = alice.post(PATH, json=SERVER).json()
    remaining = alice.post(PATH, json={**SERVER, "port": 2222}).json()
    assert bob.post(PATH, json=SERVER).status_code == 201
    old_key = alice.post(f"{KEY}/generate").json()["public_key"]
    bob_key = bob.post(f"{KEY}/generate").json()["public_key"]
    url = f"{PATH}/{first['id']}"

    assert bob.delete(url).status_code == 404
    assert alice.get(KEY).json() == {"public_key": old_key}
    assert alice.delete(url).status_code == 200
    assert alice.get(PATH).json() == [remaining]
    assert alice.get(KEY).json() == {"public_key": None}
    assert bob.get(KEY).json() == {"public_key": bob_key}
    with closing(connect()) as con:
        assert con.execute("SELECT org_id FROM client_server_keys").fetchall() == [(b,)]

    assert alice.post(f"{KEY}/generate").json()["public_key"] != old_key
