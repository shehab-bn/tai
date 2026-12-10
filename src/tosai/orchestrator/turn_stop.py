"""Track cancellable API turns by organization and chat."""
import asyncio
from collections.abc import Awaitable

from fastapi import APIRouter, Depends, HTTPException

from tosai.core import audit, plans
from . import device_api, event_stream, state, turn_progress
from .model_admin import platform_admin

routes = APIRouter()
_tasks: dict[tuple[int, str], asyncio.Task] = {}


def start(org, sid, run: Awaitable):
    task = asyncio.create_task(run)
    key = org, sid
    _tasks[key] = task

    def forget(completed):
        if _tasks.get(key) is completed:
            _tasks.pop(key, None)

    task.add_done_callback(forget)
    return task


def _cancel(task, org, sid, detail):
    task.cancel(detail)

    def finish_cancelled(completed):
        if _tasks.get((org, sid)) not in (None, completed):
            return
        if completed.cancelled():
            text = "Turn stopped." if detail == "Stopped by the chat owner." else detail
            state.finish_if_busy(sid, {"type": "error", "text": text}, org)
            event_stream.notify(sid, org)

    task.add_done_callback(finish_cancelled)


@routes.post("/sessions/{sid}/stop")
async def stop(sid: str, who=Depends(device_api.chat_auth)):
    session = state.get(sid, who.email, who.org_id)
    if session is None:
        raise HTTPException(404, "No such chat.")
    if not getattr(plans.current(who.org_id), "live_turn_progress", False):
        raise HTTPException(403, "Stopping turns is disabled on your plan.")
    task = _tasks.get((who.org_id, sid))
    if task is None or task.done():
        return {"stopping": False}
    _cancel(task, who.org_id, sid, "Stopped by the chat owner.")
    audit.record("chat_turn_stopped", who.email, org_id=who.org_id, session=sid)
    return {"stopping": True}


@routes.get("/admin/turn-latency")
def latency(who=Depends(platform_admin)):
    return turn_progress.latency()


def cancel_organization(org):
    for (candidate, sid), task in tuple(_tasks.items()):
        if candidate == org:
            _cancel(task, org, sid, "Organization access is suspended.")
