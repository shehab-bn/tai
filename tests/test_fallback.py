import asyncio
import json
from contextlib import closing

import pytest
from litellm import ModelResponse, ModelResponseStream

from tosai.core.tenancy import connect, create_org
from tosai.orchestrator import fallback, model_catalog, provider_health, router


@pytest.fixture(autouse=True)
def circuits(monkeypatch):
    monkeypatch.setattr(fallback, "breakers", fallback.Breakers())


def entry(name, **fields):
    return dict(model=name, provider_name=name, api_base="http://127.0.0.1:1", api_key="fake",
                timeout=1, num_retries=0, max_concurrent=1, context_tokens=128000,
                input_cost=10, output_cost=20) | fields


class RateLimit(Exception):
    status_code = 429


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["timeout", "429", "503", "empty", "bad_json"])
async def test_fallback_records_one_tenant_request(monkeypatch, problem):
    org = create_org("Client")
    calls = []

    async def completion(**args):
        calls.append(args["model"])
        if args["model"] == "backup":
            return ModelResponse(choices=[{"message": {"content": "ok"}}],
                                 usage={"prompt_tokens": 10, "completion_tokens": 5})
        if problem == "timeout":
            await asyncio.sleep(10)
        if problem == "429":
            raise RateLimit("secret upstream response")
        if problem == "503":
            error = RuntimeError("secret upstream response")
            error.status_code = 503
            raise error
        if problem == "empty":
            return ModelResponse(choices=[{"message": {"content": ""}}])
        return ModelResponse(choices=[{"message": {"tool_calls": [
            {"id": "call", "type": "function", "function": {"name": "test", "arguments": "[]"}}
        ]}}])

    monkeypatch.setattr(router.litellm, "acompletion", completion)
    result, model = await router.managed_complete(
        [entry("too-small", context_tokens=1), entry("primary", timeout=0.01), entry("backup")],
        [], [{"type": "function"}], "route:test", identity=(org, "same@example.invalid"),
    )
    assert (result.content, model) == ("ok", "backup")
    assert calls == ["primary", "backup"]
    with closing(connect()) as con:
        rows = con.execute("SELECT org_id, user, route, attempts, answer FROM ai_usage").fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert tuple(row[:3]) == (org, "same@example.invalid", "route:test")
    attempts = json.loads(row[3])
    assert row[4] == 1
    assert attempts[0]["outcome"] == {
        "timeout": "timeout", "429": "rate_limit", "503": "upstream_error",
        "empty": "invalid_reply", "bad_json": "invalid_reply",
    }[problem]
    assert attempts[1]["cost"] == pytest.approx(0.0002)
    assert "secret" not in row[3]


@pytest.mark.asyncio
@pytest.mark.parametrize("backup_finishes", [True, False])
async def test_stream_continuation_is_once_and_deduplicated(monkeypatch, backup_finishes):
    calls, text, markers = [], [], []

    async def completion(**args):
        model = args["model"]
        calls.append(model)
        assert args["stream_options"] == {"include_usage": True}

        async def chunks():
            success = model == "backup" and backup_finishes
            if model == "backup":
                assert args["messages"][-2]["content"] == "Already shown."
                assert args["tools"] is None
            yield ModelResponseStream(id="test", model=model, choices=[{
                "delta": {"content": "Already shown. Next." if success else "Already shown."},
                "index": 0, "finish_reason": "stop" if success else None,
            }])
            if success:
                yield ModelResponseStream(id="test", model=model, choices=[],
                                          usage={"prompt_tokens": 30, "completion_tokens": 10})
        return chunks()

    async def publish(model, piece):
        text.append(piece)

    async def resume():
        markers.append(True)

    monkeypatch.setattr(router.litellm, "acompletion", completion)
    org = create_org("Streaming client")
    request = router.managed_complete([entry("first"), entry("backup", num_retries=3), entry("third")],
                                      [], None, "test", on_text=publish, on_resume=resume,
                                      identity=(org, "same@example.invalid"))
    if backup_finishes:
        message, _ = await request
        assert message.content == "Already shown. Next."
        assert text == ["Already shown.", " Next."]
        assert markers == [True]
    else:
        with pytest.raises(fallback.RouteUnavailable):
            await request
        assert text == ["Already shown."]
        assert not markers
    assert calls == ["first", "backup"]
    with closing(connect()) as con:
        attempts_json, answer = con.execute(
            "SELECT attempts, answer FROM ai_usage WHERE org_id=?", (org,),
        ).fetchone()
    attempts = json.loads(attempts_json)
    assert len(attempts) == 2
    assert answer == (1 if backup_finishes else None)
    if backup_finishes:
        assert attempts[1]["input_tokens"] == 30
        assert attempts[1]["output_tokens"] == 10


@pytest.mark.asyncio
async def test_health_probes_open_circuit_and_allow_one_recovery(monkeypatch):
    clock = [100]
    monkeypatch.setattr(fallback, "monotonic", lambda: clock[0])
    model_catalog.save_provider("isolated", model_catalog.Provider(
        kind="ollama", base_url="http://localhost:1", health_model="probe",
    ))
    calls = []

    async def completion(**args):
        calls.append(args["model"])
        assert args["max_tokens"] == 32
        raise RateLimit()

    monkeypatch.setattr(router.litellm, "acompletion", completion)
    for _ in range(4):
        await provider_health.probe_all()
    assert calls.count("ollama_chat/probe") == 3
    assert fallback.breakers.admit("isolated") is None
    clock[0] += 60
    probe = fallback.breakers.admit("isolated")
    assert probe is not None
    assert fallback.breakers.admit("isolated") is None
    fallback.breakers.finish("isolated", probe, "ok")
    assert fallback.breakers.admit("isolated") is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "body", "category"), [
    (401, None, "credentials"),
    (429, {"error": {"code": "insufficient_quota"}}, "credit"),
])
async def test_credential_failure_is_redacted_and_failed_request_logged(monkeypatch, status, body, category):
    from tosai.orchestrator import staff_alerts

    sent = []
    monkeypatch.setenv("TOSAI_ALERT_EMAIL", "fake@example.invalid")
    monkeypatch.setattr(staff_alerts, "_next_email", 0)
    monkeypatch.setattr(staff_alerts, "_send", lambda recipient, message: sent.append((recipient, message)))

    class Unauthorized(Exception):
        status_code = status

    async def completion(**args):
        error = Unauthorized("sensitive key and customer prompt")
        error.body = body
        raise error

    monkeypatch.setattr(router.litellm, "acompletion", completion)
    org = create_org("Client")
    with pytest.raises(fallback.RouteUnavailable, match="try again"):
        await router.managed_complete([entry("primary", num_retries=3)], [], None,
                                      "route:test", identity=(org, "user"))
    assert fallback.breakers.admit("primary") is None
    assert sent == [("fake@example.invalid", f"Provider primary failed: {category}")]
    with closing(connect()) as con:
        rows = con.execute("SELECT answer, attempts FROM ai_usage WHERE org_id=?", (org,)).fetchall()
    assert len(rows) == 1
    assert rows[0][0] is None
    assert [item["outcome"] for item in json.loads(rows[0][1])] == [category]
