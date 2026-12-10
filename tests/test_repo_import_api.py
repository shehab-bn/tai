import socket
import tarfile
from contextlib import closing

import pytest

from tosai.core import audit
from tosai.core.tenancy import connect
from tosai.orchestrator import repo_import
from test_org_isolation import tenants  # noqa: F401
from test_plans import plan, setup_plan
from test_repo_import import PUBLIC, REQUEST, TOKEN, provider, tarball  # noqa: F401
from test_workspaces import endpoint


def test_import_scope_and_saved_token(tenants, monkeypatch, provider):
    a, b, alice, bob, platform, staff = tenants
    setup_plan(platform, a, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(tools=["coding"])).is_success
    assert platform.put(f"/admin/orgs/{b}/plan", json={"plan": "starter"}).is_success
    url_a, url_b = endpoint(alice), endpoint(bob)
    assert alice.put(url_a).is_success
    assert bob.put(url_b).is_success
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    assert alice.post(url_a + "/repo", json=REQUEST).status_code == 404
    monkeypatch.setenv("TOSAI_CLOUD_GIT_IMPORT", "1")
    assert alice.get("/me").json()["repo_import"] is True
    assert staff.post(url_a + "/repo", json=REQUEST).status_code == 404
    assert bob.post(url_a + "/repo", json=REQUEST).status_code == 404
    assert alice.post(url_a + "/repo", json=REQUEST, headers={"X-TosAI": "0"}).status_code == 403
    assert not provider[1]
    response = alice.post(url_a + "/repo", json={**REQUEST, "token": TOKEN})
    assert response.status_code == 204
    assert alice.get(url_a).json() == [{"path": "src.txt", "bytes": 5}]
    assert bob.get(url_b).json() == []
    assert alice.post(url_a + "/repo", json=REQUEST).status_code == 204
    assert bob.post(url_b + "/repo", json=REQUEST).status_code == 204
    assert [token for _, token in provider[1]] == [
        f"Bearer {TOKEN}", None, f"Bearer {TOKEN}", None, None, None,
    ]
    assert provider[2] == ["api.github.com", "codeload.github.com"] * 3
    assert all(pin == (socket.AF_INET, (PUBLIC, 443)) for _, pin in provider[3])
    with closing(connect()) as con:
        org, secret = con.execute("SELECT org_id, encrypted_token FROM repo_import_credentials").fetchone()
    assert org == a and TOKEN.encode() not in secret
    records = [event for event in audit.tail(org_id=a) if event["event"] == "repo_import"]
    assert len(records) == 2 and TOKEN not in repr(records)
    assert all(event["result"] == "imported" and event["size"] > 0 for event in records)
    monkeypatch.setattr(repo_import, "ATTEMPTS_PER_HOUR", 2)
    assert alice.post(url_a + "/repo", json=REQUEST).status_code == 429
    assert bob.post(url_b + "/repo", json=REQUEST).status_code == 204



def test_failed_import_preserves_workspace_and_does_not_leak_input(tenants, monkeypatch, provider):
    org, _, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(tools=["coding"])).is_success
    url = endpoint(alice)
    assert alice.put(url).is_success
    assert alice.put(url + "/file?path=before.txt", content=b"keep").is_success
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    monkeypatch.setenv("TOSAI_CLOUD_GIT_IMPORT", "1")
    provider[0]["body"] = tarball(("wrap/good", b"hello", tarfile.REGTYPE),
                                  ("wrap/../bad", b"evil", tarfile.REGTYPE))
    refused = alice.post(url + "/repo", json={**REQUEST, "token": TOKEN})
    assert refused.status_code == 422 and TOKEN not in refused.text
    assert alice.get(url + "/file?path=before.txt").content == b"keep"
    assert alice.get(url + "/file?path=good").status_code == 404
    malformed = alice.post(url + "/repo", json={**REQUEST, "token": {"secret": TOKEN}})
    assert malformed.status_code == 422 and TOKEN not in malformed.text
    records = [event for event in audit.tail(org_id=org) if event["event"] == "repo_import"]
    assert len(records) == 2 and TOKEN not in repr(records)
    assert all(event["result"] == "rejected" for event in records)


@pytest.mark.parametrize("restrictions", [False, True], ids=["active", "import-off-downgraded-expired"])
def test_forget_token_is_org_scoped_and_audited(tenants, monkeypatch, provider, restrictions):
    a, b, alice, bob, platform, staff = tenants
    setup_plan(platform, a, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(tools=["coding"])).is_success
    assert platform.put(f"/admin/orgs/{b}/plan", json={"plan": "starter"}).is_success
    url_a, url_b = endpoint(alice), endpoint(bob)
    assert alice.put(url_a).is_success and bob.put(url_b).is_success
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    monkeypatch.setenv("TOSAI_CLOUD_GIT_IMPORT", "1")
    for client, url in ((alice, url_a), (bob, url_b)):
        assert client.post(url + "/repo", json={**REQUEST, "token": TOKEN}).is_success
    if restrictions:
        monkeypatch.delenv("TOSAI_CLOUD_GIT_IMPORT")
        with closing(connect()) as con, con:
            con.execute("UPDATE code_workspaces SET expires=0 WHERE org_id=?", (a,))
        assert alice.get(url_a).status_code == 404
        assert platform.put("/admin/plans/starter", json=plan(tools=[])).is_success
        assert alice.get(url_a).status_code == 403
        identity = alice.get("/me").json()
        assert not identity.get("coding") and not identity.get("repo_import")
    assert alice.get("/me").json()["repo_credentials"] is True
    assert not staff.get("/me").json().get("repo_credentials")
    route = "/repo-credentials/token"
    payload = {"url": REQUEST["url"]}
    assert staff.request("DELETE", route, json=payload).status_code == 404
    assert alice.request("DELETE", route, json=payload, headers={"X-TosAI": "0"}).status_code == 403
    assert alice.request("DELETE", route, json={**payload, "org_id": b}).status_code == 422
    assert alice.request("DELETE", route, json=payload).status_code == 204
    with closing(connect()) as con:
        assert con.execute("SELECT org_id FROM repo_import_credentials").fetchall() == [(b,)]
    records = audit.tail(org_id=a)
    assert records[-1]["event"] == "repo_token_forgotten" and TOKEN not in repr(records)


def test_repo_download_limit_errors(tenants, monkeypatch):
    a, _, alice, _, platform, _ = tenants
    setup_plan(platform, a, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(tools=["coding"])).is_success
    url = endpoint(alice)
    assert alice.put(url).is_success
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    monkeypatch.setenv("TOSAI_CLOUD_GIT_IMPORT", "1")
    for failure in (repo_import.repo_download.DownloadTooLarge, TimeoutError):
        def download(*args):
            raise failure
        monkeypatch.setattr(repo_import.repo_download, "download", download)
        response = alice.post(url + "/repo", json=REQUEST)
        assert response.status_code == 422
        assert "Repository too large or too slow" in response.json()["detail"]


def test_repo_timeout_configuration(monkeypatch):
    for value, expected in [("bogus", 25), ("-10", 1), ("999", 120), ("42", 42)]:
        monkeypatch.setenv("TOSAI_CLOUD_GIT_DOWNLOAD_SECONDS", value)
        assert repo_import.repo_download.download_seconds() == expected
