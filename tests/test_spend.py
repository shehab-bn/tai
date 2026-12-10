from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
from threading import Barrier
from unittest.mock import AsyncMock

import pytest

from tosai.core import audit, spend
from tosai.orchestrator import paid_media, router

from test_fallback import entry
from test_org_isolation import tenants  # noqa: F401


def test_spend_limits_keep_pending_attempts_charged(tenants):
    org, other, alice, bob, platform, _ = tenants
    path = "/admin/spend"
    prices = {"input_cost": 2, "output_cost": 3}
    for client in (alice, bob):
        assert client.get(path).status_code == 403
        assert client.put(f"{path}/{org}", json={"monthly": 20, "daily": 10}).status_code == 403
    assert platform.put(f"{path}/{org}", json={"monthly": 20, "daily": 10}).status_code == 200
    barrier = Barrier(2)

    def attempt():
        barrier.wait()
        try:
            return spend.reserve((org, "alice"), 2, 2, prices)
        except spend.SpendDenied:
            return None

    with ThreadPoolExecutor(2) as workers:
        answers = list(workers.map(lambda _: attempt(), range(2)))
    first, = (reservation for reservation in answers if reservation is not None)
    second = spend.reserve((org, "different-user"), 2, 2, prices)
    with pytest.raises(spend.SpendDenied, match="monthly organization"):
        spend.reserve((org, "third-user"), 1, 1, prices)
    spend.reserve((other, "alice"), 2, 2, prices)
    item = next(row for row in platform.get(path).json()["orgs"] if row["id"] == org)
    assert item["used"] == 20 and item["warning"]
    spend.settle(first, NS(prompt_tokens=1, completion_tokens=1), prices)
    spend.settle(second, None, prices)
    spend.reserve((org, "alice"), 1, 1, prices)
    assert audit.verify()[0]


@pytest.mark.asyncio
async def test_paid_pause_stops_provider_calls_and_preserves_local_fallback(tenants, monkeypatch):
    org, _, _, _, platform, _ = tenants
    assert platform.put("/admin/spend", json={"paused": True}).json() == {"paused": True}
    call = AsyncMock(side_effect=AssertionError("Live provider must not be called."))
    monkeypatch.setattr(router.litellm, "acompletion", call)
    with pytest.raises(spend.SpendDenied, match="paused"):
        await router.managed_complete([entry("paid")], [], None, "route:paid", identity=(org, "alice"))
    with pytest.raises(paid_media.MediaUnavailable, match="paused"):
        await paid_media.OpenAIMedia().transcribe(b"invalid synthetic audio")
    call.assert_not_awaited()
    local = {**entry("local"), "local_provider": True}
    call.side_effect = None
    call.return_value = NS(choices=[NS(message=NS(content="ok", tool_calls=[]))], usage=None)
    answer, model = await router.managed_complete([entry("paid"), local], [], None, "route:mixed",
                                                  identity=(org, "alice"))
    assert answer.content == "ok" and model == "local"
    call.assert_awaited_once()
    assert call.call_args.kwargs["model"] == "local"
