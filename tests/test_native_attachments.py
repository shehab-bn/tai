"""Device-scoped attachment access and crash-safe upload receipts."""
import asyncio
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tosai.core import audit, tenancy, users
from tosai.orchestrator import attachment_api, attachment_store
from tosai.orchestrator.api import app

KEY = "test-receipt-key-with-enough-entropy"
FILE = [("files", ("test.txt", b"synthetic upload"))]


@pytest.fixture
def native(monkeypatch, isolated):
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    monkeypatch.setenv("TOSAI_SERVERS_JSON", str(isolated / "absent.json"))
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    first, second = (tenancy.create_org(name) for name in ("First", "Second"))
    devices = []
    for i, org in enumerate((first, first, second)):
        email = f"device{i}@example.invalid"
        users.add_user(email, email, "admin", "fixture-password", org_id=org)
        token, _ = users.login(email, "fixture-password", device=True)
        devices.append({"Authorization": f"Bearer {token}", "X-TosAI": "1",
                        "X-TosAI-Platform": "mac", "X-TosAI-App-Build": "1",
                        "Idempotency-Key": KEY})
    return first, devices


def client():
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


def chat(api, auth):
    return "/sessions/" + api.post("/sessions", json={}, headers=auth).json()["id"]


def post(api, url, auth, files=FILE):
    return api.post(url + "/attachments", headers=auth, files=files)


def counts():
    with closing(tenancy.connect()) as con:
        return tuple(con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                     for table in ("chat_attachments", "attachment_receipts"))


def test_crash_before_response_recovers_receipt_and_audit(native):
    org, (owner, _, _) = native
    with client() as api:
        url = chat(api, owner)
    worker = """
import json, os, sys
from pathlib import Path
from fastapi.testclient import TestClient
from tosai.core import settings
from tosai.orchestrator import attachment_store
from tosai.orchestrator.api import app

settings._default_registry_path = lambda: Path(os.environ["TOSAI_SERVERS_JSON"]).with_name("absent-staff.json")

save = attachment_store.save
def crash(*args, **kwargs):
    save(*args, **kwargs)
    os._exit(79)
attachment_store.save = crash
url, auth = json.load(sys.stdin)
with TestClient(app, base_url="https://testserver") as client:
    client.post(url + "/attachments", headers=auth,
                files=[("files", ("test.txt", b"synthetic upload"))])
"""
    result = subprocess.run([sys.executable, "-c", worker], input=json.dumps([url, owner]),
                            text=True, capture_output=True, timeout=20)
    assert result.returncode == 79, result.stderr
    with closing(tenancy.connect()) as con:
        ids = [aid for aid, in con.execute("SELECT id FROM chat_attachments")]
    with client() as api:
        assert audit.verify(org_id=org)[0]
        token, _ = users.login("device0@example.invalid", "fixture-password")
        result = api.get("/audit?export=true", headers={"Cookie": f"tosai_sid={token}"}).json()
        assert result["chain_ok"]
        assert sum(event.get("result") == "accepted" for event in result["records"]) == 1
        replay = post(api, url, owner)
        assert [item["id"] for item in replay.json()] == ids
        assert counts() == (1, 1)
        assert post(api, url, owner, [("files", ("test.txt", b"different"))]).status_code == 409
        assert api.delete(url + "/attachments/" + ids[0], headers=owner).status_code == 204
        assert post(api, url, owner).json() == [{"id": ids[0], "unavailable": True}]
        assert counts() == (0, 1)
    assert sum(event.get("result") == "accepted" for event in audit.tail(None, org_id=org)) == 1


@pytest.mark.parametrize("stage", ["body", "screened", "audit"])
def test_revocation_and_audit_failure_rollback(native, monkeypatch, stage):
    org, (owner, _, _) = native
    with client() as api:
        url = chat(api, owner)
        if stage == "body":
            original = attachment_api._bounded

            async def body(*args):
                async for chunk in original(*args):
                    await asyncio.to_thread(users.logout, owner["Authorization"].split()[1])
                    yield chunk
            monkeypatch.setattr(attachment_api, "_bounded", body)
        elif stage == "screened":
            original = attachment_api._prepare

            def prepare(*args):
                result = original(*args)
                users.logout(owner["Authorization"].split()[1])
                return result
            monkeypatch.setattr(attachment_api, "_prepare", prepare)
        else:
            def fail(*args, **kwargs):
                raise RuntimeError("audit write failed")
            monkeypatch.setattr(audit, "record_in", fail)
        assert post(api, url, owner).status_code == (500 if stage == "audit" else 401)
        assert counts() == (0, 0)
        assert not attachment_api._UPLOADS.locked()
        assert not any(event.get("result") == "accepted" for event in audit.tail(None, org_id=org))


def test_upload_committed_before_revocation_remains_available(native, monkeypatch):
    org, (owner, _, _) = native
    save = attachment_store.save

    def save_then_revoke(*args, **kwargs):
        result = save(*args, **kwargs)
        users.logout(owner["Authorization"].split()[1])
        return result

    monkeypatch.setattr(attachment_store, "save", save_then_revoke)
    with client() as api:
        url = chat(api, owner)
        accepted = post(api, url, owner)
        assert accepted.status_code == 201
        file = url + "/attachments/" + accepted.json()[0]["id"]
        assert api.get(file, headers=owner).status_code == 401
        assert post(api, url, owner).status_code == 401
        web_token, _ = users.login("device0@example.invalid", "fixture-password")
        reply = api.get(file, headers={"Cookie": f"tosai_sid={web_token}"})
        assert reply.status_code == 200
        assert reply.content == b"synthetic upload"
    assert counts() == (1, 1)
    assert sum(event.get("result") == "accepted" for event in audit.tail(None, org_id=org)) == 1


def test_receipts_are_isolated_and_deleted_with_chat(native):
    _, (owner, peer, foreign) = native
    with client() as api:
        scopes = [(auth, chat(api, auth)) for auth in (owner, owner, peer, foreign)]
        ids = {}
        for auth, url in scopes:
            accepted = post(api, url, auth)
            assert accepted.status_code == 201
            ids[url] = accepted.json()[0]["id"]
        assert len(set(ids.values())) == 4
        for auth, url in scopes:
            replayed = post(api, url, auth)
            assert replayed.status_code == 201
            assert replayed.json()[0]["id"] == ids[url]
        assert counts() == (4, 4)
        token, _ = users.login("device0@example.invalid", "fixture-password")
        removed = scopes[0][1]
        assert api.delete(removed, headers={"Cookie": f"tosai_sid={token}", "X-TosAI": "1"}).status_code == 204
        assert post(api, removed, owner).status_code == 404
        assert counts() == (3, 3)
        for auth, url in scopes[1:]:
            assert post(api, url, auth).json()[0]["id"] == ids[url]


def test_native_attachment_operations_are_scoped(native):
    _, (owner, peer, foreign) = native
    with client() as api:
        url = chat(api, owner)
        assert post(api, url, peer).status_code == 404
        assert post(api, url, foreign).status_code == 404
        aid = post(api, url, owner).json()[0]["id"]
        route = url + "/attachments"
        assert api.get(route + "/" + aid, headers=owner).content == b"synthetic upload"
        assert api.get(route, params={"ids": aid}, headers=owner).json()[0]["id"] == aid
        for auth in (peer, foreign):
            assert api.get(route, params={"ids": aid}, headers=auth).status_code == 404
            assert post(api, url, auth).status_code == 404
        for auth, path in ((owner, chat(api, owner)), (peer, chat(api, peer)), (foreign, chat(api, foreign))):
            target = path + "/attachments"
            assert api.get(target, params={"ids": aid}, headers=auth).json() == []
            assert api.get(target + "/" + aid, headers=auth).status_code == 404
            assert api.delete(target + "/" + aid, headers=auth).status_code == 404
            assert api.post(path + "/messages", json={"text": "test", "attachment_ids": [aid]},
                            headers=auth).status_code == 404
        assert api.delete(route + "/" + aid, headers={**owner, "X-TosAI": "0"}).status_code == 403
        assert api.get("http://testserver" + route + "/" + aid, headers=owner).status_code == 403
        assert api.get(route + "/" + aid, headers={**owner, "X-TosAI-App-Build": "0"}).status_code == 426
        users.logout(owner["Authorization"].split()[1])
        assert post(api, url, owner).status_code == 401
        assert counts() == (1, 1)


def test_replay_still_obeys_size_count_rate_and_concurrency(native, monkeypatch):
    from tosai.core import plans
    org, (owner, _, _) = native
    with client() as api:
        url = chat(api, owner)
        assert post(api, url, owner).status_code == 201
        default = plans.DEFAULT_ATTACHMENT_LIMITS
        from types import SimpleNamespace
        narrowed = SimpleNamespace(**{name: getattr(default, name) for name in (
            "attachment_chat_bytes", "attachment_org_bytes", "attachment_uploads_per_hour")})
        narrowed.attachment_files_per_message = 1
        narrowed.attachment_file_bytes = narrowed.attachment_text_bytes = 64
        monkeypatch.setattr(attachment_store, "limits", lambda *_: narrowed)
        assert post(api, url, owner, FILE * 2).status_code == 413
        assert post(api, url, owner, [("files", ("test.txt", b"a" * 70000))]).status_code == 413

        async def stall(*_):
            await asyncio.sleep(1)
            yield b""
        with monkeypatch.context() as fault:
            fault.setattr(attachment_api, "_bounded", stall)
            fault.setattr(attachment_api, "_BODY_TIMEOUT_SECONDS", 0.01)
            assert post(api, url, owner).status_code == 408

        async def fill():
            await attachment_api._UPLOADS.acquire()
            await attachment_api._UPLOADS.acquire()
        api.portal.call(fill)
        try:
            assert post(api, url, owner).status_code == 429
        finally:
            attachment_api._UPLOADS.release()
            attachment_api._UPLOADS.release()
        narrowed.attachment_uploads_per_hour = 1
        assert post(api, url, owner).status_code == 429
        assert counts() == (1, 1)
        assert sum(event.get("result") == "accepted" for event in audit.tail(None, org_id=org)) == 1


def test_concurrent_identical_retries_commit_once(native, monkeypatch):
    import threading

    org, (owner, _, _) = native
    barrier = threading.Barrier(2)
    original = attachment_api._prepare

    def prepare(*args):
        barrier.wait(timeout=5)
        return original(*args)

    monkeypatch.setattr(attachment_api, "_prepare", prepare)
    with client() as api:
        url = chat(api, owner)
        with ThreadPoolExecutor(max_workers=2) as pool:
            batches = list(pool.map(lambda _: post(api, url, owner), range(2)))
        assert all(response.status_code == 201 for response in batches)
        assert batches[0].json() == batches[1].json()
        assert counts() == (1, 1)
        assert sum(event.get("result") == "accepted" for event in audit.tail(None, org_id=org)) == 1


def test_device_follow_up_only_recalls_attachments_from_current_chat(native, monkeypatch):
    import time
    from types import SimpleNamespace

    from tosai.orchestrator import fallback, state

    org, (owner, peer, foreign) = native
    calls = []

    async def answer(params, messages, *args):
        calls.append(messages)
        return SimpleNamespace(content="fixture reply", tool_calls=[]), None

    monkeypatch.setattr(fallback, "response", answer)
    with client() as api:
        url = chat(api, owner)
        aid = post(api, url, owner).json()[0]["id"]
        other_ids = []
        for index, auth in enumerate((owner, peer, foreign)):
            other = chat(api, auth)
            files = [("files", ("other.txt", f"foreign content {index}".encode()))]
            other_ids.append(post(api, other, auth, files).json()[0]["id"])
        sid = url.rsplit("/", 1)[1]

        def send(body):
            assert api.post(url + "/messages", headers=owner, json=body).status_code == 202
            for _ in range(100):
                if not state.events(sid, 0, org)["busy"]:
                    return
                time.sleep(0.01)
            pytest.fail("native chat did not finish")

        send({"text": "Read my file", "attachment_ids": [aid]})
        saved = state.get(sid, "device0@example.invalid", org)
        saved.messages[1]["attachment_ids"].extend(other_ids)
        saved.save()
        send({"text": "What did it say?"})
        assert len(calls) == 2
        assert "synthetic upload" in str(calls[1])
        assert "foreign content" not in str(calls[1])
