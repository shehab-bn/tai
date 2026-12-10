import json
import time
from contextlib import closing

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from litellm.types.utils import ModelResponseStream

from tosai.core import audit, tenancy
from tosai.orchestrator import api, model_catalog, router
from test_org_isolation import tenants  # noqa: F401

PROVIDER = "/admin/providers/demo"
ROUTE = "/admin/routes/fast"
PROFILE = "route:fast"
KEY = "synthetic-provider-test-secret"


def provider(**overrides):
    return {"kind": "openai", "api_key": KEY, **overrides}


def route(model="first-model", **overrides):
    return {"label": "Fast", "steps": [{"provider": "demo", "model": model}], **overrides}


def test_platform_catalog_access_and_encrypted_storage(tenants, monkeypatch):
    _, _, alice, bob, platform, staff = tenants
    key = Fernet.generate_key()
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", key.decode())
    for client in (alice, bob, staff, TestClient(api.app)):
        for method, path in (
            ("GET", "/admin/providers"), ("GET", "/admin/routes"),
            ("PUT", PROVIDER), ("PUT", ROUTE),
            ("POST", PROVIDER + "/test"), ("POST", ROUTE + "/dry-run"),
        ):
            result = client.request(method, path, json=provider())
            assert result.status_code in (401, 403)
            assert KEY not in result.text
    assert platform.put(PROVIDER, headers={"X-TosAI": "0"}, json=provider()).status_code == 403
    assert platform.put(PROVIDER, json=provider(kind="invalid")).status_code == 422
    assert KEY not in platform.put(PROVIDER, json=provider(org_id=2)).text
    assert platform.put(ROUTE, json=route()).status_code == 422
    assert platform.put(PROVIDER, json=provider()).json()["key_hint"] == KEY[-4:]
    assert platform.put(PROVIDER, json={"kind": "openai", "input_cost": 2}).json()["key_hint"] == KEY[-4:]
    assert platform.put(PROVIDER, json={"kind": "compatible", "base_url": "https://example.invalid"}).status_code == 422
    saved = platform.put(ROUTE, json=route())
    assert saved.status_code == 200 and saved.json()["steps"][0]["vision"] is False
    capabilities = {"vision": True, "pdf_native": True, "max_images": 2}
    step = {**route()["steps"][0], **capabilities}
    assert platform.put(ROUTE, json=route(steps=[step])).status_code == 200
    saved_step = next(item for item in platform.get("/admin/routes").json()
                      if item["name"] == "fast")["steps"][0]
    assert {key: saved_step[key] for key in capabilities} == capabilities
    assert platform.put(ROUTE, json=route(steps=[{**step, "max_images": 6}])).status_code == 422
    assert KEY not in platform.get("/admin/providers").text
    with closing(tenancy.connect()) as con:
        config, ciphertext = con.execute("SELECT config, ciphertext FROM ai_providers WHERE name='demo'").fetchone()
        assert KEY not in config and KEY.encode() not in ciphertext
        assert Fernet(key).decrypt(ciphertext).decode() == KEY
    for client in (alice, bob):
        assert {"profile": PROFILE, "label": "Fast", "vision": True} in client.get("/model-routes").json()
        assert KEY not in client.get("/model-routes").text
        assert "api.openai.com" not in client.get("/model-routes").text
    assert TestClient(api.app).get("/model-routes").status_code == 401
    records = audit.tail()
    assert KEY not in json.dumps(records)
    assert [r["event"] for r in records if r["event"].endswith("_saved")][-3:] == [
        "provider_saved", "model_route_saved", "model_route_saved",
    ]
    assert audit.verify()[0]


def test_missing_master_key_fails_closed(tenants, monkeypatch):
    _, _, _, _, platform, _ = tenants
    monkeypatch.delenv("TOSAI_PROVIDER_MASTER_KEY", raising=False)
    assert platform.put(PROVIDER, json=provider()).status_code == 503
    assert all(row["name"] != "demo" for row in platform.get("/admin/providers").json())


def test_managed_chat_hot_reload_and_probe_isolation(tenants, monkeypatch):
    _, _, alice, bob, platform, _ = tenants
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", Fernet.generate_key().decode())
    calls = []

    async def completion(**kwargs):
        assert kwargs["api_key"] == KEY
        assert kwargs["api_base"] == "https://api.openai.com/v1"
        assert kwargs["tools"] is None
        calls.append(kwargs["model"])
        if not kwargs["stream"]:
            return router.litellm.ModelResponse(choices=[{"message": {"content": "OK"}}])

        async def chunks():
            yield ModelResponseStream(
                id="test-completion", model=kwargs["model"],
                choices=[{"delta": {"content": kwargs["model"]}, "index": 0, "finish_reason": "stop"}],
            )
        return chunks()

    monkeypatch.setattr(router.litellm, "acompletion", completion)
    assert platform.put(PROVIDER, json=provider()).status_code == 200
    assert platform.put(ROUTE, json=route()).status_code == 200
    assert platform.post(PROVIDER + "/test", json={"model": "probe-model"}).json() == {"model": "openai/probe-model"}
    assert platform.post(ROUTE + "/dry-run").json() == {"model": "openai/first-model"}
    assert model_catalog.route_entries("fast", tools=True) == []
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    assert bob.get(f"/sessions/{sid}/events").status_code == 404

    def send_and_wait(expected):
        assert alice.post(f"/sessions/{sid}/messages", json={"text": "synthetic chat"}).status_code == 202
        for _ in range(100):
            batch = alice.get(f"/sessions/{sid}/events").json()
            if not batch["busy"]:
                assert batch["events"][-1] == expected
                return
            time.sleep(0.01)
        pytest.fail("Chat turn did not finish")

    send_and_wait({"type": "done", "text": "openai/first-model"})
    assert platform.put(ROUTE, json=route("new-model")).status_code == 200
    send_and_wait({"type": "done", "text": "openai/new-model"})
    assert platform.put(PROVIDER, json={"kind": "openai", "enabled": False}).status_code == 200
    assert alice.post("/sessions", json={"profile": PROFILE}).status_code == 422
    send_and_wait({"type": "error", "text": "The selected model route could not answer. Please try again shortly."})
    assert calls == ["openai/probe-model", "openai/first-model", "openai/first-model", "openai/new-model"]


@pytest.mark.asyncio
async def test_order_tool_capability_and_sanitized_failure(monkeypatch, caplog):
    from tosai.orchestrator import fallback

    monkeypatch.setattr(fallback, "breakers", fallback.Breakers())
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", Fernet.generate_key().decode())
    model_catalog.save_provider("demo", model_catalog.Provider(**provider(max_concurrent=1)))
    model_catalog.save_route("fast", model_catalog.Route(label="Fast", steps=[
        model_catalog.Step(provider="demo", model="text", timeout=5),
        model_catalog.Step(provider="demo", model="tools", timeout=10, retries=2, tools=True),
    ]))
    assert model_catalog.route_entries("local", tools=True)[0]["model"] == "ollama_chat/tos-pro-max"
    calls = []

    async def fail(**kwargs):
        calls.append((kwargs["model"], kwargs["timeout"], kwargs["num_retries"]))
        raise RuntimeError(kwargs["api_key"])

    monkeypatch.setattr(router.litellm, "acompletion", fail)
    with pytest.raises(RuntimeError, match="could not answer") as error:
        await router.complete([], [], PROFILE)
    assert KEY not in str(error.value) and KEY not in caplog.text
    assert calls == [("openai/text", 5, 0), ("openai/tools", 10, 0), ("openai/tools", 10, 0)]
    calls.clear()
    monkeypatch.setattr(fallback, "breakers", fallback.Breakers())
    with pytest.raises(RuntimeError, match="could not answer"):
        await router.complete([], [{"type": "function"}], PROFILE)
    assert calls == [("openai/tools", 10, 0)] * 3
    calls.clear()
    monkeypatch.setattr(fallback, "breakers", fallback.Breakers())
    with model_catalog.reserve("demo", 1):
        with pytest.raises(RuntimeError, match="could not answer"):
            await router.complete([], [], PROFILE)
    assert calls == []


def test_unreadable_credential_does_not_block_local_route_step(tenants, monkeypatch):
    _, _, _, _, platform, _ = tenants
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", Fernet.generate_key().decode())
    assert platform.put(PROVIDER, json=provider()).status_code == 200
    assert platform.put(ROUTE, json=route(steps=[
        {"provider": "demo", "model": "remote"},
        {"provider": "local", "model": "local-model"},
    ])).status_code == 200
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", Fernet.generate_key().decode())

    async def completion(**kwargs):
        assert kwargs["model"] == "ollama_chat/local-model"
        assert kwargs["api_base"] == "http://127.0.0.1:11434"
        assert kwargs["api_key"] != KEY
        return router.litellm.ModelResponse(choices=[{"message": {"content": "OK"}}])

    monkeypatch.setattr(router.litellm, "acompletion", completion)
    assert platform.post(PROVIDER + "/test", json={"model": "remote"}).status_code == 502
    assert platform.post(ROUTE + "/dry-run").json() == {"model": "ollama_chat/local-model"}


def test_provider_concurrency_slot_releases_after_failure():
    with pytest.raises(ValueError), model_catalog.reserve("demo", 1):
        with pytest.raises(RuntimeError, match="concurrency limit"):
            with model_catalog.reserve("demo", 1):
                pytest.fail("Provider accepted a second concurrent call")
        raise ValueError("Synthetic failure")
    with model_catalog.reserve("demo", 1):
        pass
