"""Run a web chat turn and publish the persisted events."""
from __future__ import annotations

import asyncio
from time import monotonic

from fastapi import HTTPException

from tosai.core import audit, plans
from tosai.core.plans import QuotaExceeded

from . import analysis_chat, code_tools, event_stream, state, turn_progress, workspace_tools
from .fallback import RouteUnavailable
from .agent import Agent, Approver, Session


async def run(
    session: Session, text: str, approver: Approver, *, enable_tools: bool = True,
    code_mode: bool = True, attachment_ids=(), display_choice=None,
) -> None:
    sid = session.id
    event_stream.notify(sid, session.org_id)
    started = monotonic()
    first_token = None

    def persist(event: dict) -> None:
        if display_choice and event["type"] in {"assistant", "assistant_delta"}:
            event = {**event, "model": display_choice.label, "display_model": True}
        state.append(sid, event, session.org_id)
        event_stream.notify(sid, session.org_id)

    progress = (turn_progress.Progress(persist)
                if getattr(plans.current(session.org_id), "live_turn_progress", False) else None)

    def emit(event: dict) -> None:
        nonlocal first_token
        if progress:
            progress.observe(event)
            if first_token is None and event["type"] in {"assistant_delta", "assistant"}:
                first_token = round((monotonic() - started) * 1000)
        persist(event)

    def finish_progress(success):
        if progress:
            progress.finish(success)
            audit.record("chat_latency", session.user, org_id=session.org_id, profile=session.profile,
                         first_ms=first_token, total_ms=round((monotonic() - started) * 1000), success=success)

    try:
        options = {} if enable_tools else {"enable_tools": False}
        if enable_tools and analysis_chat.available(session.org_id):
            options["enable_analysis"] = True
        if code_tools.project(session):
            options["enable_project"] = code_mode
        elif workspace_tools.available(session):
            options["enable_workspace"] = True
        if display_choice:
            options["display_choice"] = display_choice
            if display_choice.tier.chat_only:
                options.update(enable_tools=False, enable_analysis=False, enable_project=False, enable_workspace=False)
        async with Agent(approver, emit, stream_text=True, **options) as agent:
            reply = await agent.send(session, text, **({"attachment_ids": attachment_ids} if attachment_ids else {}))
        event = {"type": "done", "text": reply}
    except asyncio.CancelledError as exc:
        finish_progress(False)
        text = "Turn interrupted by API shutdown."
        if exc.args == ("Stopped by the chat owner.",):
            text = "Turn stopped."
        elif exc.args == ("Organization access is suspended.",):
            text = "Organization access is suspended."
        state.finish(sid, {"type": "error", "text": text}, session.org_id)
        event_stream.notify(sid, session.org_id)
        raise
    except HTTPException as exc:
        event = {"type": "error", "text": exc.detail}
    except (RouteUnavailable, QuotaExceeded) as exc:
        event = {"type": "error", "text": str(exc)}
    except Exception:  # Provider exception text can contain private inputs and backend metadata.
        event = {"type": "error", "text": "TosAI could not complete this turn."}
    finish_progress(event["type"] == "done")
    state.finish(sid, event, session.org_id)
    event_stream.notify(sid, session.org_id)
