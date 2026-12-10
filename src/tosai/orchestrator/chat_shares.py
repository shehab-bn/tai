"""Owner-gated snapshots and bounded, anonymous read-only access."""
import asyncio
import hashlib
import json
import secrets
import threading
import time
from collections import Counter, deque
from contextlib import closing
from datetime import UTC, datetime
from uuid import uuid4

from cryptography.fernet import InvalidToken
from starlette.requests import ClientDisconnect

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from tosai.core import audit, org_control, plans
from tosai.core.tenancy import connect

from . import attachment_store, share_snapshot
from .identity import auth
from .model_admin import platform_admin

routes = APIRouter()
PUBLIC_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow",
                  "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; sandbox"}
_GATE = threading.Lock()
_RECENT = deque()
_PER_SOURCE = Counter()
_SOURCE_LIMIT = 12
_GLOBAL_LIMIT = 60


class ShareOptions(BaseModel, extra="forbid"):
    days: int | None = Field(default=7, ge=1, le=30)
    images: bool = False
    downloads: bool = False


class PublicRequest(BaseModel, extra="forbid"):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS chat_shares (
        id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, org_id INTEGER NOT NULL,
        chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created REAL NOT NULL, expires REAL, snapshot BLOB NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS chat_share_views (
        org_id INTEGER NOT NULL, day TEXT NOT NULL, views INTEGER NOT NULL,
        PRIMARY KEY(org_id, day)
    )""")


def scope(who):
    if not who.id:
        raise HTTPException(403, "An account is required.")
    return who.org_id, who.id


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


@routes.post("/sessions/{sid}/shares", status_code=201)
def create(sid: str, body: ShareOptions, who=Depends(auth)):
    org, user_id = scope(who)
    now = time.time()
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        chat = con.execute("SELECT messages,busy FROM api_chats WHERE id=? AND org_id=? AND user=?",
                           (sid, org, who.email)).fetchone()
        if not chat:
            raise HTTPException(404, "Chat unavailable.")
        if chat[1]:
            raise HTTPException(409, "Wait for the chat to finish before sharing.")
        plan = plans.assigned(con, org)
        if not plan or not plan.chat_sharing or org_control.suspended(con, org):
            raise HTTPException(403, "Chat sharing is unavailable on this plan.")
        setup(con)
        con.execute("DELETE FROM chat_shares WHERE org_id=? AND expires<=?", (org, now))
        if con.execute("SELECT count(*) FROM chat_shares WHERE org_id=?", (org,)).fetchone()[0] >= plan.share_links:
            raise HTTPException(429, "Active share limit reached.")
        snapshot = share_snapshot.build(con, sid, org, who.email, json.loads(chat[0]), body.images, body.downloads)
        token = secrets.token_urlsafe(32)
        share = uuid4().hex
        expires = now + body.days * 86400 if body.days is not None else None
        con.execute("INSERT INTO chat_shares VALUES (?,?,?,?,?,?,?,?)",
                    (share, digest(token), org, sid, user_id, now, expires,
                     attachment_store.cipher().encrypt(json.dumps(snapshot).encode())))
        audit.record_in(con, "chat_share_created", who.email, org_id=org, share=share, session=sid,
                        expires=expires, images=body.images, downloads=body.downloads)
    return JSONResponse({"id": share, "token": token, "expires": expires}, status_code=201,
                        headers={"Cache-Control": "no-store"})


@routes.get("/settings/shares")
def list_shares(who=Depends(auth)):
    org, uid = scope(who)
    with closing(connect()) as con, con:
        setup(con)
        rows = con.execute("""SELECT s.id, s.chat_id, c.title, s.expires FROM chat_shares s
            JOIN api_chats c ON c.id=s.chat_id AND c.org_id=s.org_id
            WHERE s.org_id=? AND s.user_id=? AND (s.expires IS NULL OR s.expires>?)
            ORDER BY s.created DESC""", (org, uid, time.time()))
        return [{"id": share, "chat_id": sid, "title": title, "expires": expires}
                for share, sid, title, expires in rows]


@routes.delete("/settings/shares/{share}")
def revoke(share: str, who=Depends(auth)):
    org, uid = scope(who)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if not con.execute("DELETE FROM chat_shares WHERE id=? AND org_id=? AND user_id=?",
                           (share, org, uid)).rowcount:
            raise HTTPException(404, "Share unavailable.")
        audit.record_in(con, "chat_share_revoked", who.email, org_id=org, share=share)
    return {"revoked": True}


def rate_limit(source):
    now = time.monotonic()
    with _GATE:
        while _RECENT and _RECENT[0][0] <= now - 60:
            _, expired_source = _RECENT.popleft()
            _PER_SOURCE[expired_source] -= 1
            if not _PER_SOURCE[expired_source]:
                del _PER_SOURCE[expired_source]
        if len(_RECENT) >= _GLOBAL_LIMIT or _PER_SOURCE[source] >= _SOURCE_LIMIT:
            return False
        _RECENT.append((now, source))
        _PER_SOURCE[source] += 1
        return True


@routes.post("/public/chat-share")
async def view(request: Request):
    def failure(status, text):
        return JSONResponse({"detail": text}, status_code=status, headers=PUBLIC_HEADERS)

    try:
        raw = bytearray()
        async with asyncio.timeout(5):
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 128:
                    return failure(404, "Share unavailable.")
                raw.extend(chunk)
        body = PublicRequest.model_validate_json(raw)
    except (ValueError, ClientDisconnect, TimeoutError):
        return failure(404, "Share unavailable.")
    if not rate_limit(request.client.host if request.client else "?"):
        return failure(429, "Shared chat rate limit reached.")
    day = datetime.now(UTC).date().isoformat()
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        row = con.execute("""SELECT s.id,s.org_id,s.snapshot FROM chat_shares s
            JOIN users u ON u.id=s.user_id AND u.org_id=s.org_id AND u.disabled=0
            WHERE s.token_hash=? AND (s.expires IS NULL OR s.expires>?)""",
                          (digest(body.token), time.time())).fetchone()
        if not row:
            return failure(404, "Share unavailable.")
        share, org, snapshot = row
        plan = plans.assigned(con, org)
        if not plan or not plan.chat_sharing or org_control.suspended(con, org):
            return failure(404, "Share unavailable.")
        if not con.execute("""INSERT INTO chat_share_views VALUES (?,?,1)
            ON CONFLICT(org_id,day) DO UPDATE SET views=views+1 WHERE views<?
            """, (org, day, plan.share_views_per_day)).rowcount:
            return failure(429, "Shared chat view limit reached.")
        try:
            messages = json.loads(attachment_store.cipher().decrypt(snapshot))
        except (InvalidToken, HTTPException, ValueError):
            con.rollback()
            return failure(503, "Share unavailable.")
        audit.record_in(con, "chat_share_viewed", "public_share", org_id=org, share=share, count=1)
    return JSONResponse({"messages": messages}, headers=PUBLIC_HEADERS)


@routes.get("/admin/share-usage")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        setup(con)
        shares = dict(con.execute("SELECT org_id,count(*) FROM chat_shares GROUP BY org_id"))
        views = dict(con.execute("SELECT org_id,views FROM chat_share_views WHERE day=?",
                                 (datetime.now(UTC).date().isoformat(),)))
    return [{"org_id": org, "links": shares.get(org, 0), "views": views.get(org, 0)}
            for org in sorted(shares.keys() | views.keys())]
