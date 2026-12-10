"""Background probes share the chat circuit breakers."""
import asyncio
import logging

from . import model_catalog, router
from .fallback import RouteUnavailable

log = logging.getLogger("tosai.provider_health")


async def probe_all():
    async def probe(entry):
        try:
            await router.probe([entry], health=True)
        except RouteUnavailable:
            pass

    await asyncio.gather(*(probe(entry) for entry in health_entries()))


async def run():
    while True:
        await asyncio.sleep(60)
        try:
            await probe_all()
        except Exception:
            log.error("Could not run provider health probes")


def health_entries() -> list[dict]:
    models = {}
    for route in model_catalog.routes():
        for step in route["steps"]:
            models.setdefault(step["provider"], step["model"])
    entries = []
    for provider in model_catalog.providers():
        name = provider["name"]
        model = provider.get("health_model") or models.get(name)
        if provider["enabled"] and model:
            try:
                entries.append(model_catalog.probe_entry(name, model))
            except (model_catalog.KeyUnavailable, KeyError):
                continue
    return entries
