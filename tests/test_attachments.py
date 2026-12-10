import asyncio
import base64
import json
from contextlib import closing

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient

from tosai.core import audit, plans, tenancy, users
from tosai.orchestrator import attachment_api, attachment_content as content


@pytest.fixture
def clients(monkeypatch, tmp_path):
    from tosai.orchestrator.api import app

    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    one, two = tenancy.create_org("One"), tenancy.create_org("Two")
    accounts = [users.add_user(email, email, "viewer", "fixture-password", org_id=org)
                for email, org in (("alice@example.invalid", one), ("bob@example.invalid", two),
                                   ("peer@example.invalid", one))]
    with TestClient(app, client=(tmp_path.name, 50000)) as client:
        sessions = []
        for account in accounts:
            client.cookies.clear()
            response = client.post("/auth/login", json={"email": account.email, "password": "fixture-password"})
            assert response.status_code == 200, response.text
            sessions.append({"Cookie": f"tosai_sid={client.cookies['tosai_sid']}", "X-TosAI": "1"})
        client.cookies.clear()
        sid = client.post("/sessions", json={}, headers=sessions[0]).json()["id"]
        yield client, f"/sessions/{sid}", sessions, one, two


def upload(client, url, headers, *items):
    return client.post(url + "/attachments", files=[("files", item) for item in items], headers=headers)


def test_owner_isolation_encryption_audit_and_cascade(clients):
    client, url, (alice, bob, peer), one, two = clients
    payload = b"unique harmless document marker"
    result = upload(client, url, alice, ("wrong.png", payload, "image/png"))
    assert result.status_code == 201, result.text
    item, = result.json()
    assert item["mime"] == "text/plain"
    target = url + "/attachments/" + item["id"]
    for outsider in (bob, peer):
        assert client.get(target, headers=outsider).status_code == 404
        assert client.delete(target, headers=outsider).status_code == 404
        assert client.delete(url, headers=outsider).status_code == 404
        assert upload(client, url, outsider, ("note.txt", payload)).status_code == 404
    assert client.delete(target, headers={"Cookie": alice["Cookie"]}).status_code == 403
    downloaded = client.get(target, headers=alice)
    assert downloaded.content == payload
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert downloaded.headers["content-security-policy"] == "default-src 'none'; sandbox"
    with closing(tenancy.connect()) as con:
        ciphertext, = con.execute("SELECT content FROM chat_attachment_blobs").fetchone()
    assert payload not in ciphertext
    assert client.delete(target, headers=alice).status_code == 204
    assert client.get(target, headers=alice).status_code == 404
    assert upload(client, url, alice, ("note.txt", payload)).status_code == 201
    assert client.delete(url, headers=alice).status_code == 204
    with closing(tenancy.connect()) as con:
        for table in ("api_chats", "chat_attachments", "chat_attachment_blobs"):
            assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    exported = str(audit.tail(None, org_id=one))
    assert "accepted" in exported and "chat_deleted" in exported
    assert payload.decode() not in exported and "wrong.png" not in exported
    assert "accepted" not in str(audit.tail(None, org_id=two))


def test_file_count_size_storage_and_hourly_limits(clients):
    client, url, (alice, _, _), one, _ = clients
    plan = plans.Plan(label="Small", routes=["default"], monthly_tokens=100,
                      requests_per_minute=10, max_chat_chars=100, max_users=5, max_servers=0,
                      attachment_text_bytes=4, attachment_files_per_message=1,
                      attachment_chat_bytes=5, attachment_org_bytes=5, attachment_uploads_per_hour=5)
    with closing(tenancy.connect()) as con, con:
        plans.setup(con)
        con.execute("INSERT INTO plans VALUES (?, ?)", ("small", plan.model_dump_json()))
        con.execute("INSERT INTO org_plans VALUES (?, ?)", (one, "small"))
    item = ("note.txt", b"okay")
    assert upload(client, url, alice, item, item).status_code == 413
    assert upload(client, url, alice, ("note.txt", b"12345")).status_code == 413
    assert upload(client, url, alice, item).status_code == 201
    assert upload(client, url, alice, item).status_code == 413
    sid = client.post("/sessions", json={}, headers=alice).json()["id"]
    assert upload(client, f"/sessions/{sid}", alice, item).status_code == 413
    assert upload(client, url, alice, item).status_code == 429


@pytest.mark.parametrize("raw", [
    b"PK\x03\x04fake zip", b"<svg xmlns='example'/>", b"<!DOCTYPE html><p>test</p>",
    b"prefix\x00suffix", b"\xff\xf0", b"#!/bin/sh\necho hi",
    b"-----BEGIN OPENSSH PRIVATE KEY-----", b'{"api_key": "fixture-value"}',
    b"AWS_SECRET_ACCESS_KEY=fixture-value", b"Bearer synthetic_0123456789",
    b"export API_KEY=fixture-value", b"source setup; export ACCESS_TOKEN=fixture-value",
    b"- password: fixture-value", b"Authorization: Basic dGVzdDpmaXh0dXJl",
    b"<config><ns:api_key>fixture-value</ns:api_key></config>",
])
def test_refuses_unsupported_types_and_secrets(raw):
    with pytest.raises(HTTPException, match="422"):
        content.prepare(raw, content.sniff(raw), 1024, 1)


def test_binary_parser_protocol_and_secret_rejection(monkeypatch):
    png = b"\x89PNG\r\n\x1a\n"
    raw = png + b"image plus extra payload"
    captured = []

    def execute(files, quota, command, **options):
        captured.append((files, command, options))
        payload = {"image": base64.b64encode(png + b"clean").decode()}
        if " PDF " in command:
            payload = {"text": "ordinary PDF page", "strings": ["export API_KEY=fixture-private-value"]}
        return {"exit_code": 0, "output": json.dumps(payload)}

    monkeypatch.setattr(content.workspace_runner, "execute", execute)
    assert content.prepare(raw, content.sniff(raw), 1024, 7)[0] == png + b"clean"
    assert captured[0][0]["upload"] == raw
    assert captured[0][2]["org_id"] == 7
    with pytest.raises(HTTPException, match="credentials"):
        content.prepare(b"%PDF-1.7\n%%EOF", "PDF", 1024, 7)
    with pytest.raises(HTTPException, match="ending"):
        content.prepare(b"%PDF-1.7\n%%EOF\n<script>", "PDF", 1024, 7)


def test_binary_fails_closed_when_runtime_unavailable(monkeypatch):
    monkeypatch.setattr(content.workspace_runner, "configuration", lambda: None)
    with pytest.raises(HTTPException, match="503"):
        content.prepare(b"GIF89a", "GIF", 100, 1)


def test_rejections_do_not_persist_or_audit_secret_material(clients, monkeypatch):
    client, url, (alice, _, _), one, _ = clients
    secret = b"password=synthetic-sensitive-content"
    assert upload(client, url, alice, ("ordinary.txt", secret)).status_code == 422
    assert upload(client, url, alice, (".env.local", b"innocuous")).status_code == 422
    monkeypatch.delenv("TOSAI_ATTACHMENT_MASTER_KEY")
    unavailable = upload(client, url, alice, ("ordinary.txt", b"plain document"))
    assert unavailable.status_code == 503
    assert "TOSAI_ATTACHMENT_MASTER_KEY" in unavailable.json()["detail"]
    with closing(tenancy.connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM chat_attachment_blobs").fetchone() == (0,)
    log = str(audit.tail(None, org_id=one))
    assert "rejected_422" in log and "rejected_503" in log
    assert secret.decode() not in log and ".env.local" not in log


def test_pdf_extracted_text_is_encrypted(clients, monkeypatch):
    client, url, (alice, _, _), _, _ = clients
    raw = b"%PDF-1.7\n%%EOF"
    marker = "synthetic extracted text"
    monkeypatch.setattr(content.workspace_runner, "execute", lambda *args, **kw: {
        "exit_code": 0, "output": json.dumps({"text": marker, "strings": ["synthetic metadata"]}),
    })
    response = upload(client, url, alice, ("note.txt", raw, "text/plain"))
    assert response.status_code == 201
    item, = response.json()
    assert item["mime"] == "application/pdf" and marker not in response.text
    assert client.get(url + "/attachments/" + item["id"], headers=alice).content == raw
    with closing(tenancy.connect()) as con:
        extracted, = con.execute("SELECT extracted FROM chat_attachment_blobs").fetchone()
    from tosai.orchestrator.attachment_store import cipher
    assert marker.encode() not in extracted
    assert cipher().decrypt(extracted) == marker.encode()


def test_stalled_upload_closes_partial_form_and_releases_slot(clients, monkeypatch):
    client, url, (alice, _, _), org, _ = clients
    monkeypatch.setattr(attachment_api, "_BODY_TIMEOUT_SECONDS", 0.05)
    partial_files = []
    headers_finished = attachment_api._Parser.on_headers_finished

    def track_file(parser):
        headers_finished(parser)
        partial_files.append(parser._files_to_close_on_error[-1])

    monkeypatch.setattr(attachment_api._Parser, "on_headers_finished", track_file)

    async def stalled_body():
        yield b'--fixture\r\nContent-Disposition: form-data; name="files"; filename="note.txt"\r\n\r\npartial'
        await asyncio.sleep(60)

    async def exercise():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            for _ in range(3):
                result = await asyncio.wait_for(http.post(
                    url + "/attachments", content=stalled_body(),
                    headers={**alice, "Content-Type": "multipart/form-data; boundary=fixture"},
                ), timeout=2)
                assert result.status_code == 408
                assert result.json()["detail"] == "Attachment upload timed out."

    asyncio.run(exercise())
    assert len(partial_files) == 3 and all(file.closed for file in partial_files)
    with closing(tenancy.connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM chat_attachments").fetchone() == (0,)
    assert str(audit.tail(None, org_id=org)).count("rejected_408") == 3
    assert upload(client, url, alice, ("note.txt", b"complete")).status_code == 201


def test_metadata_scoped_to_chat_and_owner(clients):
    client, url, (alice, bob, peer), _, _ = clients
    original = upload(client, url, alice, ("example.txt", b"hello")).json()[0]
    params = [("ids", "deleted"), ("ids", original["id"])]
    for outsider in (bob, peer):
        assert client.get(url + "/attachments", params=params, headers=outsider).status_code == 404
    other = client.post("/sessions", json={}, headers=alice).json()["id"]
    assert client.get(f"/sessions/{other}/attachments", params=params, headers=alice).json() == []
    assert client.get(url + "/attachments", params=params, headers=alice).json() == [
        {key: original[key] for key in ("id", "name", "mime", "kind", "size")}
    ]
    assert client.delete(url + "/attachments/" + original["id"], headers=alice).status_code == 204
    assert client.get(url + "/attachments", params=params, headers=alice).json() == []


@pytest.mark.parametrize("name", ["con.txt", "NUL", "CoM1.notes.txt", "LPT².txt", "aux .txt", "a.", "a "])
def test_windows_unsafe_attachment_names(name):
    from fastapi import HTTPException
    from tosai.orchestrator.attachment_content import validate_name

    with pytest.raises(HTTPException, match="Invalid attachment name"):
        validate_name(name)
    validate_name("console.txt")
