"""Exercise Staff data analysis with synthetic attachments and human decisions."""
import base64
import json
import os
import time
from contextlib import closing
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tosai.core import audit, plans, tenancy, users
from tosai.orchestrator import agent, analysis_chat, router, state
from test_analysis_inputs import spreadsheet, workbook
from test_attachment_send import assign
from test_attachments import upload

STAFF = tenancy.STAFF_ORG
CODE = """from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

values = pd.read_csv('/inputs/1.csv')['amount']
Path('/work/output/result.csv').write_text('total\\n' + str(values.sum()) + '\\n')
values.plot()
plt.savefig('/work/output/chart.png', metadata={'Description': 'Synthetic PNG metadata'})
"""


class EmptyTools:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def list_tools(self):
        return []


@pytest.fixture
def staff(monkeypatch, tmp_path):
    from tosai.orchestrator.api import app

    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("TOSAI_CLOUD", raising=False)
    monkeypatch.setattr(agent, "Client", lambda *_: EmptyTools())
    assign(STAFF, ["default"], 500_000, data_analysis=True, analysis_runs_per_day=1)
    with closing(tenancy.connect()) as con, con:
        con.execute("DELETE FROM org_plans WHERE org_id=?", (STAFF,))
    monkeypatch.setenv("TOSAI_STAFF_ANALYSIS_PLAN", "uploads")
    other_org = tenancy.create_org("Other")
    accounts = [users.add_user(f"{name}@example.invalid", name, "admin", "fixture-password", org_id=org)
                for name, org in (("owner", STAFF), ("peer", STAFF), ("outsider", other_org))]
    with TestClient(app, client=(tmp_path.name, 50000)) as client:
        headers = []
        for account in accounts:
            client.cookies.clear()
            response = client.post("/auth/login", json={"email": account.email, "password": "fixture-password"})
            assert response.status_code == 200
            headers.append({"Cookie": f"tosai_sid={client.cookies['tosai_sid']}", "X-TosAI": "1"})
        client.cookies.clear()
        sid = client.post("/sessions", json={}, headers=headers[0]).json()["id"]
        aid = upload(client, f"/sessions/{sid}", headers[0], ("source.csv", b"amount\n2\n3\n")).json()[0]["id"]
        yield client, headers, sid, aid, other_org


def _wait(predicate):
    for _ in range(600):
        if result := predicate():
            return result
        time.sleep(0.05)
    pytest.fail("Timed out waiting for chat state")


def _model(monkeypatch, aid, code=CODE, advertised=True):
    async def complete(messages, tools, profile, **options):
        assert (analysis_chat.DEFINITION in tools) == advertised
        if messages[-1]["role"] == "tool":
            assert code not in str(messages)
            return SimpleNamespace(content=messages[-1]["content"], tool_calls=[]), "fake"
        assert aid in str(messages[-1]["content"]) or messages[-1]["content"] == "Analyze" or not advertised
        tool = SimpleNamespace(name="run_analysis", arguments=json.dumps({"attachment_ids": [aid], "code": code}))
        return SimpleNamespace(content=None, tool_calls=[SimpleNamespace(id="tool1", function=tool)]), "fake"

    monkeypatch.setattr(router, "complete", complete)


def _send(client, headers, sid, aid):
    assert client.post(f"/sessions/{sid}/messages", headers=headers,
                       json={"text": "Analyze the data", "attachment_ids": [aid]}).status_code == 202


def _pending(client, headers):
    return _wait(lambda: client.get("/approvals", headers=headers).json())[0]


def _decide(client, headers, aid, decision):
    return client.post(f"/approvals/{aid}", headers=headers, json={"approve": decision})


def _events(sid):
    return state.events(sid, 0, STAFF)


def _done(sid):
    _wait(lambda: not _events(sid)["busy"])
    return _events(sid)["events"]


def test_approval_quota_and_scoped_output(staff, monkeypatch):
    client, (owner, peer, outsider), sid, aid, other_org = staff
    _model(monkeypatch, aid)
    executions = []
    monkeypatch.setattr(analysis_chat.workspace_runner, "configuration", lambda **kw: object())

    def execute(files, quota, argv, **options):
        executions.append(options)
        assert files["analysis.py"] == CODE.encode()
        assert options["analysis_inputs"] == {"1.csv": b"amount\n2\n3\n"}
        return {"exit_code": 0, "output": json.dumps({"result.csv": base64.b64encode(b"total\n5\n").decode()})}

    monkeypatch.setattr(analysis_chat.workspace_runner, "execute", execute)
    _send(client, owner, sid, aid)
    request = _pending(client, owner)
    assert request["args"] == {"attachment_ids": [aid], "code": CODE}
    assert not executions
    for headers in (peer, outsider):
        assert client.get("/approvals", headers=headers).json() == []
        assert _decide(client, headers, request["id"], True).status_code == 404
    assert _decide(client, owner, request["id"], False).status_code == 200
    _done(sid)
    assert not executions

    _send(client, owner, sid, aid)
    accepted = _pending(client, owner)["id"]
    assert _decide(client, owner, accepted, True).status_code == 200
    assert _decide(client, owner, accepted, True).status_code == 404
    events = _done(sid)
    assert len(executions) == 1 and executions[0]["analysis_limits"].seconds <= 30
    outputs = next(item["attachment_ids"] for item in events if item["type"] == "analysis_completed")
    target = f"/sessions/{sid}/attachments/{outputs[0]}"
    assert client.get(target, headers=owner).content == b"total\n5\n"
    assert client.get(target + "?preview=1", headers=owner).json() == {"rows": [["total"], ["5"]]}
    for headers in (peer, outsider):
        assert client.get(target + "?preview=1", headers=headers).status_code == 404
    other = client.post("/sessions", json={}, headers=owner).json()["id"]
    assert client.get(f"/sessions/{other}/attachments/{outputs[0]}", headers=owner).status_code == 404

    _send(client, owner, sid, aid)
    assert _decide(client, owner, _pending(client, owner)["id"], True).status_code == 200
    assert "Daily analysis run limit reached." in str(_done(sid))
    assert len(executions) == 1
    records = [row for row in audit.tail(None, org_id=STAFF) if row["event"] == "run_analysis"]
    assert {row["result"] for row in records} == {"declined", "started", "completed", "quota"}
    assert CODE not in str(records) and "total" not in str(records)
    assert "run_analysis" not in str(audit.tail(None, org_id=other_org))


def test_analysis_configuration_and_foreign_inputs(staff, monkeypatch):
    client, (owner, _, _), sid, aid, _ = staff
    _model(monkeypatch, aid)
    monkeypatch.setattr(analysis_chat.workspace_runner, "configuration", lambda **kw: object())
    monkeypatch.setattr(analysis_chat.workspace_runner, "execute", lambda *a, **kw: pytest.fail("ran analysis"))
    _send(client, owner, sid, aid)
    request = _pending(client, owner)
    assert client.delete(f"/sessions/{sid}/attachments/{aid}", headers=owner).status_code == 204
    assert _decide(client, owner, request["id"], True).status_code == 200
    assert "No such attachment." in str(_done(sid))
    foreign = upload(client, f"/sessions/{sid}", owner, ("source.csv", b"amount\n4\n")).json()[0]["id"]
    _model(monkeypatch, foreign)
    other = client.post("/sessions", json={}, headers=owner).json()["id"]
    assert client.post(f"/sessions/{other}/messages", headers=owner, json={"text": "Analyze"}).status_code == 202
    # The tool's own scope check refuses an ID even when it comes from model arguments.
    events = _done(other)
    assert "Analysis refused" in str(events)
    assert not any(item["type"] == "approval_needed" for item in events)
    with closing(tenancy.connect()) as con:
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='analysis_daily'").fetchone()


def test_staff_xlsx_upload_gated_and_screened(staff, monkeypatch):
    client, (owner, _, outsider), sid, _, _ = staff
    path = f"/sessions/{sid}"
    response = upload(client, path, owner, ("input.xlsx", workbook()))
    assert response.status_code == 201 and response.json()[0]["kind"] == "dataset"
    assert upload(client, path, owner, ("input.xlsx", workbook(
        **{"xl/_rels/workbook.xml.rels": "<Relationship TargetMode='External'/>"}))).status_code == 422
    secret = workbook("<worksheet><t>export API_KEY=fixture-value</t></worksheet>")
    assert upload(client, path, owner, ("input.xlsx", secret)).status_code == 422
    other = client.post("/sessions", json={}, headers=outsider).json()["id"]
    assert upload(client, f"/sessions/{other}", outsider, ("input.xlsx", workbook())).status_code == 422
    assert not analysis_chat.available(99)
    assert not plans.Plan.model_fields["data_analysis"].default
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    assert not analysis_chat.available(STAFF)
    monkeypatch.delenv("TOSAI_CLOUD")
    monkeypatch.delenv("TOSAI_STAFF_ANALYSIS_PLAN")
    assert not analysis_chat.available(STAFF)


@pytest.mark.parametrize(("name", "raw"), [
    ("chart.png", b"<svg/>"), ("result.txt", b"export API_KEY=fixture-secret"),
    ("result.csv", b"value\n=1+1\n"), ("../../x", b"bad"),
])
def test_analysis_output_validation(name, raw):
    plan = plans.DEFAULT_ATTACHMENT_LIMITS
    with pytest.raises((ValueError, analysis_chat.HTTPException)):
        analysis_chat._prepare_outputs(json.dumps({name: base64.b64encode(raw).decode()}), plan, STAFF, None)


@pytest.mark.skipif(not (os.getenv("TOSAI_TEST_WORKSPACE_DOCKER") and os.getenv("TOSAI_ANALYSIS_IMAGE")),
                    reason="requires a preloaded analysis image")
@pytest.mark.parametrize("xlsx", [False, True])
def test_real_staff_analysis_reencodes_chart(staff, monkeypatch, xlsx):
    client, (owner, _, _), sid, aid, _ = staff
    code = CODE
    if xlsx:
        response = upload(client, f"/sessions/{sid}", owner, ("sheet.xlsx", spreadsheet()))
        assert response.status_code == 201
        aid = response.json()[0]["id"]
        code = code.replace("read_csv('/inputs/1.csv')", "read_excel('/inputs/1.xlsx')")
    _model(monkeypatch, aid, code)
    _send(client, owner, sid, aid)
    assert _decide(client, owner, _pending(client, owner)["id"], True).status_code == 200
    events = _done(sid)
    result = [item["attachment_ids"] for item in events if item["type"] == "analysis_completed"]
    assert len(result) == 1, events
    files = [client.get(f"/sessions/{sid}/attachments/{item}", headers=owner) for item in result[0]]
    csv, png = sorted(files, key=lambda response: response.headers["content-type"], reverse=True)
    assert csv.content == b"total\n5\n"
    assert png.content.startswith(b"\x89PNG\r\n\x1a\n") and b"Synthetic PNG metadata" not in png.content
