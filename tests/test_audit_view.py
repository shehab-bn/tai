from datetime import datetime, timezone

from fastapi.testclient import TestClient

from tosai.core import audit
from tosai.orchestrator.api import app


ADMIN = {"Authorization": "Bearer audit-admin"}


def test_audit_filters_and_export(monkeypatch, isolated):
    monkeypatch.setenv("TOSAI_API_TOKENS", "audit-admin:alice:admin,audit-reader:bob:operator")
    with TestClient(app) as client:
        times = iter(
            datetime(2026, 1, day, hour, tzinfo=timezone.utc).timestamp()
            for day, hour in [(1, 23), (2, 0), (2, 1), (2, 2), (2, 3), (2, 23), (3, 0)]
        )
        with monkeypatch.context() as clock:
            clock.setattr(audit, "time", type("Clock", (), {"time": staticmethod(lambda: next(times))}))
            audit.record("approval", "alice", args={"server": "dead"}, risk="change")
            first = audit.record("approval", "alice", args={"server": "dead"}, risk="change")
            audit.record("write", "bob", server="dead")
            audit.record("write", "alice", server="other")
            audit.record("read", "alice", server="dead")
            last = audit.record("write", "alice", server="dead")
            audit.record("write", "alice", server="dead")

        filters = {
            "user": "alice", "server": "dead", "risk": "change",
            "start": "2026-01-02", "end": "2026-01-02", "n": 1,
        }
        page = client.get("/audit", params=filters, headers=ADMIN)
        assert page.status_code == 200
        assert page.json()["records"] == [last]
        assert page.json()["chain_ok"] is True

        params = {**filters, "export": "true"}
        export = client.get("/audit", params=params, headers=ADMIN)
        assert export.status_code == 200
        assert export.headers["content-disposition"] == 'attachment; filename="tosai-audit.json"'
        assert export.headers["cache-control"] == "no-store"
        assert export.json()["records"] == [first, last]
        assert export.json()["chain_ok"] is True
        assert client.get("/audit", params=params).status_code == 401
        assert client.get(
            "/audit", params=params, headers={"Authorization": "Bearer audit-reader"}
        ).status_code == 403
        assert client.get("/audit", params={**filters, "start": "2026-01-03"}, headers=ADMIN).status_code == 422
        assert client.get("/audit", params={"risk": "unknown"}, headers=ADMIN).status_code == 422
