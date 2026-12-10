from contextlib import closing

from cryptography.fernet import Fernet

from tosai.core import audit, brain_knowledge, tenancy
from test_org_isolation import tenants  # noqa: F401
from test_plans import plan, setup_plan


def test_brain_admin_scopes_sources_and_allows_deletion_after_downgrade(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    route = "/settings/brain/sources"
    assert alice.get(route).json() == {"enabled": False, "sources": []}
    assert platform.get(route).status_code == 403
    assert alice.get(route, headers={"Authorization": "Bearer legacy"}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(brain_knowledge=True)).status_code == 200
    cipher = Fernet(Fernet.generate_key())
    chunks = [("synthetic source", [1.0] + [0.0] * 1535)]
    with closing(tenancy.connect()) as con:
        source = brain_knowledge.add_source(con, org, cipher, chunks)
        other_source = brain_knowledge.add_source(con, other, cipher, chunks)
    assert alice.get(route).json() == {"enabled": True, "sources": [{"id": source, "chunks": 1}]}
    assert bob.get(route).json() == {"enabled": False, "sources": [{"id": other_source, "chunks": 1}]}
    assert bob.delete(f"{route}/{source}").status_code == 404
    assert alice.delete(f"{route}/{source}", headers={"X-TosAI": "0"}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(brain_knowledge=False)).status_code == 200
    assert alice.delete(f"{route}/{source}").json() == {"deleted": True}
    assert alice.get(route).json() == {"enabled": False, "sources": []}
    assert bob.get(route).json()["sources"] == [{"id": other_source, "chunks": 1}]
    entries = [row for row in audit.tail(org_id=org) if row["event"] == "brain_source_deleted"]
    assert len(entries) == 1 and entries[0]["source"] == source
    assert "synthetic source" not in repr(entries)


def test_brain_ingestion_requires_entitlement_and_audits_only_committed_sources(tenants, monkeypatch):
    from tosai.orchestrator import brain_admin

    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    route = "/settings/brain/sources"
    headers = {"Content-Type": "text/plain"}
    payload = b"Synthetic product facts"
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    assert alice.post(route, content=payload, headers=headers).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(brain_knowledge=True)).status_code == 200
    assert alice.post(route, content=payload, headers=headers).status_code == 503
    calls = []

    def embed(_url, *, headers, json):
        calls.append(json["input"])
        return {"data": [{"index": 0, "embedding": [1.0] + [0.0] * 1535}]}

    from tosai.orchestrator.api import app

    monkeypatch.setitem(app.dependency_overrides, brain_admin.embeddings_backend, lambda: (embed, "mock-key"))
    assert alice.post(route, content=payload, headers={**headers, "X-TosAI": "0"}).status_code == 403
    assert alice.post(route, content=b"a" * (128 * 1024 + 1), headers=headers).status_code == 413
    assert alice.post(route, content=b"export API_KEY=synthetic-credential", headers=headers).status_code == 422
    assert not calls
    response = alice.post(route, content=payload, headers=headers)
    assert response.status_code == 201, response.text
    source = response.json()["id"]
    assert alice.get(route).json()["sources"] == [{"id": source, "chunks": 1}]
    assert bob.get(route).json()["sources"] == []
    assert bob.delete(f"{route}/{source}").status_code == 404
    entries = [entry for entry in audit.tail(org_id=org) if entry["event"] == "brain_source_added"]
    assert len(entries) == 1 and entries[0]["source"] == source
    assert payload.decode() not in repr(entries)
    assert not any(entry["event"] == "brain_source_added" for entry in audit.tail(org_id=other))


def test_brain_cache_purge_is_org_scoped_and_available_without_entitlement(tenants):
    from tosai.core import brain_cache

    org, other, alice, bob, platform, _ = tenants
    cipher, index_key = Fernet(Fernet.generate_key()), b"synthetic-index-key"
    args = {"route": "default", "question": "Store hours?"}
    with closing(tenancy.connect()) as con, con:
        brain_cache.initialize(con)
        for org_id in (org, other):
            brain_cache.save_approved(con, org_id, cipher, index_key, **args,
                                      answer="Synthetic approved FAQ", ttl=300)

    route = "/settings/brain/answers"
    assert platform.delete(route).status_code == 403
    assert alice.delete(route, headers={"X-TosAI": "0"}).status_code == 403
    assert alice.delete(route).json() == {"deleted": 1}
    with closing(tenancy.connect()) as con:
        opts = {**args, "enabled": True, "public_context": True}
        assert brain_cache.lookup(con, org, cipher, index_key, **opts) is None
        assert brain_cache.lookup(con, other, cipher, index_key, **opts) == "Synthetic approved FAQ"
    entries = [row for row in audit.tail(org_id=org) if row["event"] == "brain_answers_purged"]
    assert len(entries) == 1 and entries[0]["count"] == 1
    assert "Synthetic approved FAQ" not in repr(entries)
    assert bob.delete(route).json() == {"deleted": 1}


def test_brain_pdf_uses_screened_extraction_only(tenants, monkeypatch):
    from tosai.orchestrator import attachment_content, brain_admin
    from tosai.orchestrator.api import app

    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(brain_knowledge=True)).status_code == 200
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    calls = []

    def embed(_url, *, headers, json):
        calls.extend(json["input"])
        return {"data": [{"index": 0, "embedding": [1.0] + [0.0] * 1535}]}

    def extract(raw, fmt, limit, org_id):
        assert (fmt, org_id) == ("PDF", org)
        return raw, "Screened PDF text"

    monkeypatch.setitem(app.dependency_overrides, brain_admin.embeddings_backend, lambda: (embed, "mock-key"))
    monkeypatch.setattr(attachment_content, "_binary", extract)
    route = "/settings/brain/sources"
    headers = {"Content-Type": "application/pdf"}
    assert alice.post(route, content=b"not PDF", headers=headers).status_code == 422
    assert alice.post(route, content=b"%PDF-1.7\ntruncated", headers=headers).status_code == 422
    assert not calls
    response = alice.post(route, content=b"%PDF-1.7\nsynthetic bytes\n%%EOF", headers=headers)
    assert response.status_code == 201, response.text
    assert calls == ["Screened PDF text"]
    assert bob.delete(f"{route}/{response.json()['id']}").status_code == 404
