"""Server-sent events backed by the durable chat event cursor."""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import Callable

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from tosai.core.tenancy import STAFF_ORG

from . import public_events, state

_listeners: dict[tuple[int, str], set[asyncio.Event]] = defaultdict(set)


def notify(sid: str, org_id: int = STAFF_ORG) -> None:
    for listener in _listeners.get((org_id, sid), ()):
        listener.set()


async def frames(sid: str, after: int, authorize: Callable[[], object | None], org_id: int = STAFF_ORG):
    deadline = asyncio.get_running_loop().time() + 60
    changed = asyncio.Event()
    key = (org_id, sid)
    listeners = _listeners[key]
    listeners.add(changed)
    try:
        while asyncio.get_running_loop().time() < deadline:
            changed.clear()
            try:
                viewer = authorize()
            except HTTPException:
                return
            batch = state.events(sid, after, org_id)
            if viewer is not None and not getattr(viewer, "platform_admin", False):
                batch = public_events.visible(batch)
            after = batch["next"]
            yield f"id: {after}\ndata: {json.dumps(batch)}\n\n"
            try:
                await asyncio.wait_for(changed.wait(), timeout=15)
            except TimeoutError:
                pass  # Send a fresh snapshot as a keepalive.
    finally:
        listeners.remove(changed)
        if not listeners:
            del _listeners[key]


def response(sid: str, after: int, authorize: Callable[[], object | None], org_id: int = STAFF_ORG) -> StreamingResponse:
    return StreamingResponse(
        frames(sid, max(0, after), authorize, org_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )
