import struct
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tosai.core import audit, tenancy
from tosai.orchestrator import paid_media
from test_org_isolation import tenants  # noqa: F401
from test_plans import plan, setup_plan


def wav(frames=4, rate=16000):
    count = frames * 2
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + count, b"WAVE", b"fmt ",
                       16, 1, 1, rate, rate * 2, 2, 16, b"data", count) + bytes(count)


def test_voice_auth_format_daily_limit_and_no_persistence(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    endpoint = "/voice/transcribe"
    mocked = AsyncMock(return_value="Synthetic transcript")
    monkeypatch.setattr(paid_media, "adapter", SimpleNamespace(transcribe=mocked))
    assert alice.post(endpoint, content=wav()).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(speech_to_text=True, transcriptions_per_day=1)).status_code == 200
    assert bob.post(endpoint, content=wav()).status_code == 403
    assert alice.post(endpoint, content=wav(), headers={"X-TosAI": "0"}).status_code == 403
    assert alice.post(endpoint, content=wav(rate=192000)).status_code == 422
    assert alice.post(endpoint, content=wav(frames=48000 * 31)).status_code == 413
    response = alice.post(endpoint, content=wav())
    assert response.json() == {"text": "Synthetic transcript"}
    assert response.headers["cache-control"] == "no-store"
    assert alice.post(endpoint, content=wav()).status_code == 429
    mocked.assert_awaited_once_with(wav())
    assert platform.get("/admin/media-usage").json() == [{"org_id": org, "operation": "transcribe", "count": 1}]
    assert "Synthetic transcript" not in repr(audit.tail(org_id=org))
    with closing(tenancy.connect()) as con:
        assert not con.execute("SELECT 1 FROM api_chats WHERE org_id=?", (org,)).fetchone()


async def test_paid_adapter_does_not_resolve_or_call_a_custom_provider(monkeypatch):
    monkeypatch.setenv("TOSAI_PAID_MEDIA_PROVIDER", "synthetic-media")
    monkeypatch.setattr(paid_media.model_catalog, "providers",
                        lambda: [{"name": "synthetic-media", "kind": "openai", "enabled": True}])
    monkeypatch.setattr(paid_media.model_catalog, "probe_entry", lambda *_: {
        "api_base": "https://example.invalid", "model": "openai/fixture", "api_key": "synthetic-credential",
    })

    def forbidden(**_):
        raise AssertionError("No HTTP client may be created for a custom destination.")

    monkeypatch.setattr(paid_media.httpx, "AsyncClient", forbidden)
    import pytest

    with pytest.raises(paid_media.MediaUnavailable, match="not configured"):
        await paid_media.OpenAIMedia().transcribe(wav())


def test_read_aloud_is_scoped_and_short_lived(tenants, monkeypatch):
    from collections import OrderedDict

    from tosai.orchestrator import state, tts_api
    from test_plans import PROFILE

    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    state.append(sid, {"type": "assistant_delta", "text": "Partial"}, org)
    state.append(sid, {"type": "assistant", "text": "A synthetic answer"}, org)
    state.append(sid, {"type": "assistant", "text": "export API_KEY=synthetic"}, org)
    endpoint = f"/sessions/{sid}/read-aloud"
    speak = AsyncMock(return_value=b"ID3synthetic-audio")
    monkeypatch.setattr(paid_media, "adapter", SimpleNamespace(speak=speak))
    monkeypatch.setattr(tts_api, "_cache", OrderedDict())
    assert alice.post(endpoint, json={"index": 1}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(text_to_speech=True, spoken_answers_per_day=3)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    assert bob.post(endpoint, json={"index": 1}).status_code == 404
    assert alice.post(endpoint, json={"index": 1}, headers={"X-TosAI": "0"}).status_code == 403
    assert alice.post(endpoint, json={"index": 0}).status_code == 404
    assert alice.post(endpoint, json={"index": 2}).status_code == 422
    a = alice.post(endpoint, json={"index": 1})
    b = alice.post(endpoint, json={"index": 1})
    assert a.content == b.content == b"ID3synthetic-audio"
    assert a.headers["content-type"] == "audio/mpeg"
    speak.assert_awaited_once_with("A synthetic answer")
    later = tts_api.monotonic() + 121
    monkeypatch.setattr(tts_api, "monotonic", lambda: later)
    assert alice.post(endpoint, json={"index": 1}).status_code == 200
    assert speak.await_count == 2
    assert alice.post(endpoint, json={"index": 1}).status_code == 429
    assert "A synthetic answer" not in repr(audit.tail(org_id=org))
