"""Organization-admin management of encrypted knowledge sources."""
import asyncio
import time
from contextlib import closing
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, HTTPException, Request
from typing import Literal

from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from tosai.core import audit, brain_cache, brain_knowledge, plans
from tosai.core.tenancy import connect

from . import attachment_content
from .attachment_store import cipher
from .brain_ingest import _MAX_SOURCE_BYTES, ingest_text
from .identity import auth

routes = APIRouter(prefix="/settings/brain")
_ingestion_slots = BoundedSemaphore(2)


def org_admin(who=Depends(auth)):
    if not who.id or who.role != "admin":
        raise HTTPException(403, "Organization admin access is required.")
    return who


@routes.get("/sources")
def sources(who=Depends(org_admin)):
    with closing(connect()) as con, con:
        brain_knowledge.initialize(con)
        plan = plans.assigned(con, who.org_id)
        rows = con.execute(
            """SELECT source_id, count(*) FROM brain_chunks
               WHERE org_id=? GROUP BY source_id ORDER BY source_id""", (who.org_id,),
        )
        return {"enabled": bool(plan and plan.brain_knowledge), "sources": [
            {"id": source, "chunks": count} for source, count in rows
        ]}


@routes.delete("/sources/{source}")
def forget(source: str, who=Depends(org_admin)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        brain_knowledge.initialize(con)
        removed = con.execute("DELETE FROM brain_chunks WHERE org_id=? AND source_id=?",
                              (who.org_id, source)).rowcount
        if not removed:
            raise HTTPException(404, "Knowledge source unavailable.")
        audit.record_in(con, "brain_source_deleted", who.email, org_id=who.org_id,
                        source=source, chunks=removed)
    return {"deleted": True}


def embeddings_backend():
    """Live provider wiring is disabled pending provider admission controls."""
    return None


def require_ingestion(con, org_id):
    plan = plans.assigned(con, org_id)
    if not plan or not plan.brain_knowledge:
        raise HTTPException(403, "Knowledge ingestion is disabled on your plan.")


def save_source(who, payload, media_type, backend):
    transport, key = backend
    with closing(connect()) as con:
        require_ingestion(con, who.org_id)

        def audit_source(source, chunks):
            require_ingestion(con, who.org_id)
            audit.record_in(con, "brain_source_added", who.email, org_id=who.org_id,
                            source=source, chunks=chunks)

        try:
            if media_type == "application/pdf":
                if attachment_content.sniff(payload) != "PDF":
                    raise HTTPException(422, "Send a valid PDF document.")
                _, extracted, _ = attachment_content.prepare(payload, "PDF", _MAX_SOURCE_BYTES, who.org_id)
            else:
                extracted = payload.decode("utf-8-sig")
            source = ingest_text(con, who.org_id, cipher(), extracted,
                                 transport=transport, key=key, on_save=audit_source)
        except ValueError:
            raise HTTPException(422, "Knowledge text could not be screened, embedded, or stored.") from None
    return {"id": source}


@routes.post("/sources", status_code=201)
async def add(request: Request, who=Depends(org_admin), backend=Depends(embeddings_backend)):
    with closing(connect()) as con:
        require_ingestion(con, who.org_id)
    if backend is None:
        raise HTTPException(503, "Knowledge embeddings are not configured.")
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type not in ("text/plain", "text/markdown", "application/pdf"):
        raise HTTPException(415, "Send knowledge sources as UTF-8 text, Markdown, or PDF.")
    if not _ingestion_slots.acquire(blocking=False):
        raise HTTPException(429, "Knowledge ingestion is busy. Try again shortly.")
    try:
        payload = bytearray()
        try:
            async with asyncio.timeout(15):
                async for chunk in request.stream():
                    if len(payload) + len(chunk) > _MAX_SOURCE_BYTES:
                        raise HTTPException(413, "Knowledge sources are limited to 128 KiB.")
                    payload.extend(chunk)
        except TimeoutError:
            raise HTTPException(408, "Knowledge source upload timed out.") from None
        return await run_in_threadpool(save_source, who, bytes(payload), media_type, backend)
    finally:
        _ingestion_slots.release()


@routes.delete("/answers")
def purge_answers(who=Depends(org_admin)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        brain_cache.initialize(con)
        removed = brain_cache.purge(con, who.org_id)
        audit.record_in(con, "brain_answers_purged", who.email,
                        org_id=who.org_id, count=removed)
    return {"deleted": removed}


class PublicAnswer(BaseModel):
    route: str = Field(min_length=1, max_length=96)
    question: str = Field(min_length=1, max_length=4096)
    answer: str = Field(min_length=1, max_length=32768)
    ttl: int = Field(default=86400, ge=1, le=brain_cache.MAX_TTL)
    approved_public: Literal[True]


@routes.post("/answers", status_code=201)
async def publish_answer(request: Request, who=Depends(org_admin)):
    payload = bytearray()
    try:
        async with asyncio.timeout(15):
            async for chunk in request.stream():
                if len(payload) + len(chunk) > 65536:
                    raise HTTPException(413, "FAQ request is too large.")
                payload.extend(chunk)
        item = PublicAnswer.model_validate_json(payload)
    except TimeoutError:
        raise HTTPException(408, "FAQ request timed out.") from None
    except ValueError:
        raise HTTPException(422, "Invalid public FAQ request.") from None
    return await run_in_threadpool(_publish_answer, item, who)


def _publish_answer(item, who):
    from .brain_turn import cache_key

    for content in (item.question, item.answer):
        attachment_content._reject_secret(content)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plan = plans.assigned(con, who.org_id)
        if not plan or not plan.brain_knowledge or item.route not in plan.routes:
            raise HTTPException(403, "FAQ publishing is unavailable for this plan and route.")
        brain_cache.initialize(con)
        try:
            brain_cache.save_approved(con, who.org_id, cipher(), cache_key(), route=item.route,
                                      question=item.question, answer=item.answer, ttl=item.ttl)
        except ValueError:
            raise HTTPException(422, "FAQ entry exceeds its storage limits.") from None
        audit.record_in(con, "brain_answer_published", who.email, org_id=who.org_id, route=item.route)
    return {"published": True}


@routes.get("/usage")
def usage(who=Depends(org_admin)):

    with closing(connect()) as con:
        table = con.execute("SELECT 1 FROM sqlite_master WHERE name='audit_events'").fetchone()
        counts = {} if not table else {
            result: (count, savings) for result, count, savings in con.execute("""
                SELECT json_extract(entry, '$.result'), count(*),
                       sum(json_extract(entry, '$.saved')) FROM audit_events
                WHERE org_id=? AND json_extract(entry, '$.event')='brain_turn'
                  AND json_extract(entry, '$.ts') >= ? GROUP BY 1
            """, (who.org_id, plans.month_start(time.time())))
        }
    return {"turns": sum(count for count, _ in counts.values()),
            "cache_hits": counts.get("cache_hit", (0, 0))[0],
            "knowledge_hits": counts.get("knowledge_hit", (0, 0))[0],
            "estimated_tokens_saved": counts.get("cache_hit", (0, 0))[1] or 0}
