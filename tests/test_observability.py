import logging

from test_org_isolation import tenants  # noqa: F401


def test_request_ids_and_health_keep_metadata_content_free(tenants, monkeypatch, caplog):
    _, _, alice, bob, platform, _ = tenants
    monkeypatch.setenv("TOSAI_REQUEST_LOGS", "1")
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    private = "synthetic-private-path"
    response = alice.get(f"/sessions/{private}/events", params={"secret": private}, headers={"X-Request-ID": private})
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32 and request_id != private
    assert request_id in caplog.text and "/sessions/{sid}/events" in caplog.text
    assert private not in caplog.text
    assert alice.get("/healthz").json() == {"ok": True}
    assert bob.get("/readyz").json() == {"ready": True}
    assert bob.get("/metrics").status_code == 403
    assert bob.get("/admin/system-health").status_code == 403
    assert "tosai_http_requests_total" in platform.get("/metrics").text
    assert platform.get("/admin/system-health").json()["disk_free_bytes"] > 0
