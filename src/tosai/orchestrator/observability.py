"""Request correlation and content-free service health."""
from collections import Counter
from contextlib import closing
import json
import logging
import os
import shutil
import sqlite3
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse, JSONResponse

from tosai.core.tenancy import connect
from .model_admin import platform_admin

routes = APIRouter()
_LOG = logging.getLogger("uvicorn.error")
_lock = Lock()
_totals = Counter()


class RequestTelemetry:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        start = monotonic()
        status = 500

        async def forward(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [(key, value) for key, value in message.get("headers", []) if key != b"x-request-id"]
                message = {**message, "headers": [*headers, (b"x-request-id", request_id.encode())]}
            await send(message)

        try:
            await self.app(scope, receive, forward)
        finally:
            route = getattr(scope.get("route"), "path", "unmatched")
            duration = round((monotonic() - start) * 1000)
            with _lock:
                _totals[status // 100] += 1
            event = {"event": "request", "request_id": request_id, "route": route,
                     "status": status, "duration_ms": duration}
            if os.getenv("TOSAI_REQUEST_LOGS") == "1":
                emit = _LOG.warning if duration > 1500 and "/stream" not in route else _LOG.info
                emit(json.dumps(event, separators=(",", ":")))


@routes.get("/healthz")
def healthz():
    return {"ok": True}


@routes.get("/readyz")
def readyz():
    try:
        with closing(connect()) as con:
            con.execute("SELECT 1 FROM orgs LIMIT 1").fetchone()
    except (OSError, RuntimeError, sqlite3.Error):
        return JSONResponse({"ready": False}, status_code=503)
    return {"ready": True}


@routes.get("/metrics", response_class=PlainTextResponse)
def metrics(who=Depends(platform_admin)):
    with _lock:
        lines = [f'tosai_http_requests_total{{status_class="{code}xx"}} {count}'
                 for code, count in sorted(_totals.items())]
    return "\n".join(["# TYPE tosai_http_requests_total counter", *lines]) + "\n"


@routes.get("/admin/system-health")
def system_health(who=Depends(platform_admin)):
    from tosai.core.settings import data_dir
    from . import fallback, model_catalog, workspace_runner

    providers = []
    with fallback.breakers.lock:
        breakers = dict(fallback.breakers.states)
    for provider in model_catalog.providers():
        name = provider["name"]
        active = any((key == name or isinstance(key, tuple) and key[0] == name)
                     and circuit.until > monotonic() for key, circuit in breakers.items())
        providers.append({"name": name, "enabled": provider["enabled"], "circuit_open": active})
    return {"disk_free_bytes": shutil.disk_usage(data_dir()).free, "providers": providers,
            "sandbox_configured": bool(workspace_runner.configuration())}
