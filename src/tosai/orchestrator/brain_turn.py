"""Use organization knowledge only on fresh, tool-free chat turns."""
import asyncio
import os
import sqlite3
from contextlib import closing
from threading import BoundedSemaphore

from cryptography.fernet import InvalidToken
from fastapi import HTTPException

from tosai.core import audit, brain_cache, brain_knowledge, plans
from tosai.core.brain_embeddings import embed
from tosai.core.tenancy import connect

from . import attachment_content, brain_admin
from .attachment_store import cipher

_slots = BoundedSemaphore(2)


def cache_key():
    return os.environ["TOSAI_ATTACHMENT_MASTER_KEY"].encode("ascii")


def _prepare(session, question):
    try:
        attachment_content._reject_secret(question)
        with closing(connect()) as con, con:
            plan = plans.assigned(con, session.org_id)
            if not plan or not plan.brain_knowledge:
                return None, ""
            encryption = cipher()
            brain_cache.initialize(con)
            answer = brain_cache.lookup(
                con, session.org_id, encryption, cache_key(), route=session.profile,
                question=question, enabled=True, public_context=True,
            )
            if answer is not None:
                return answer, ""
            brain_knowledge.initialize(con)
            has_sources = con.execute("SELECT 1 FROM brain_chunks WHERE org_id=? LIMIT 1",
                                      (session.org_id,)).fetchone()
        backend = brain_admin.embeddings_backend()
        if backend is None or not has_sources:
            return None, ""
        transport, key = backend
        vector, = embed(transport, key, [question])
        with closing(connect()) as con, con:
            current = plans.assigned(con, session.org_id)
            if not current or not current.brain_knowledge:
                return None, ""
            budget = current.brain_prompt_tokens
            passages = brain_knowledge.retrieve(con, session.org_id, encryption, vector,
                                                budget=budget, min_score=0.5)
        return None, brain_knowledge.fenced_prompt(passages, budget)
    except (HTTPException, InvalidToken, ValueError, sqlite3.Error):
        return None, ""
    finally:
        _slots.release()


async def prepare(session, question):
    if not question.strip() or len(question.encode()) > 4096 or not _slots.acquire(blocking=False):
        return None, ""
    task = asyncio.create_task(asyncio.to_thread(_prepare, session, question))
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=1.5)
    except TimeoutError:
        return None, ""


def record(session, result, *, estimated_tokens_saved=0):
    audit.record("brain_turn", session.user, org_id=session.org_id, result=result,
                 saved=estimated_tokens_saved)
