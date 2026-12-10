from tosai.orchestrator.artifact_preview import document
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_artifact_preview_is_inert():
    markup = document("html", '<script>parent.localStorage</script><a href="https://example.invalid">'
                      '<img src="https://example.invalid/" onerror="alert(1)"><h1>Safe &amp; sound</h1>'
                      '<meta http-equiv="refresh" content="0; url=https://example.invalid"></a>')
    assert "default-src 'none'" in markup
    assert "<script" not in markup and "href=" not in markup and "onerror" not in markup
    assert "https://example.invalid" not in markup and "<h1>Safe &amp; sound</h1>" in markup
    svg = document("svg", '<svg viewBox="0 0 20 20" onload="x"><foreignObject/><use href="/secret"/>'
                   '<rect width="10" fill="url(https://example.invalid)"/></svg>')
    assert '<svg viewBox="0 0 20 20">' in svg
    assert all(text not in svg for text in ("onload", "foreignObject", "<use", "url("))
    assert "A → B" in document("mermaid", "graph TD\nA --> B")
    assert "<img" not in document("mermaid", 'graph TD\nA --> <img src=x>')


def test_artifacts_are_disabled_scoped_versioned_and_capped(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    url = f"/sessions/{sid}/artifacts"
    body = {"kind": "html", "title": "Example", "source": "<h1>First</h1>"}
    assert alice.post(url, json=body).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(artifacts=True, artifact_versions=2)).status_code == 200
    assert alice.post(url, json={**body, "source": "é" * 33000}).status_code == 413
    saved = alice.post(url, json=body).json()
    artifact = f"{url}/{saved['id']}"
    assert bob.get(url).status_code == 404
    assert bob.get(f"{artifact}/1").status_code == 404
    assert bob.post(artifact, json=body).status_code == 404
    assert alice.post(artifact, json={**body, "source": "<p>Second</p>"}).json()["version"] == 2
    assert alice.post(artifact, json=body).status_code == 429
    assert alice.get(f"{artifact}/1").json()["source"] == body["source"]
    download = alice.get(f"{artifact}/1?download=true")
    assert download.headers["content-type"].startswith("text/plain")
    assert download.headers["content-disposition"].startswith("attachment")
    assert platform.get("/admin/artifact-usage").json() == [{"org_id": org, "versions": 2}]
