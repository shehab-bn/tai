"""Human-triggered source import scoped to a Cloud chat and its organization."""
import http.client
import json
import re
import tempfile
import time
from contextlib import closing
from threading import BoundedSemaphore

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from tosai.core import audit
from tosai.core.settings import cloud_git_import_enabled, cloud_mode
from tosai.core.tenancy import STAFF_ORG, connect
from . import model_catalog, repo_archive, repo_download, workspaces
from .identity import auth
from .workspace_api import _body
from .workspace_archive import MAX_ARCHIVE_BYTES

routes = APIRouter()
_download_slots = BoundedSemaphore(4)
HOUR = 3600
ATTEMPTS_PER_HOUR = 5


def _input(raw):
    body = json.loads(raw)
    if not isinstance(body, dict) or set(body) - {"url", "branch", "token"}:
        raise ValueError
    url, branch, token = (body.get(key) for key in ("url", "branch", "token"))
    if (not isinstance(url, str) or not isinstance(branch, str)
            or any(ord(char) <= 32 or ord(char) >= 127 for char in url)
            or (token is not None and (not isinstance(token, str)
                or not re.fullmatch(r"[A-Za-z0-9_./+=~-]{1,2048}", token)))):
        raise ValueError
    host, repo, target = repo_download.repository(url, branch)
    return host, repo, branch, target, token


def _setup_credentials(con):
    con.execute("""CREATE TABLE IF NOT EXISTS repo_import_credentials (
        org_id INTEGER NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
        host TEXT NOT NULL, repo TEXT NOT NULL, encrypted_token BLOB NOT NULL,
        PRIMARY KEY (org_id, host, repo))""")


def _admit(con, org, host, repo, token):
    con.execute("""CREATE TABLE IF NOT EXISTS repo_import_attempts (
        org_id INTEGER NOT NULL REFERENCES orgs(id) ON DELETE CASCADE, attempted REAL NOT NULL)""")
    con.execute("""CREATE INDEX IF NOT EXISTS repo_import_attempts_window
        ON repo_import_attempts(org_id, attempted)""")
    cutoff = time.time() - HOUR
    con.execute("DELETE FROM repo_import_attempts WHERE attempted <= ?", (cutoff,))
    count = con.execute("SELECT COUNT(*) FROM repo_import_attempts WHERE org_id=?", (org,)).fetchone()[0]
    if count >= ATTEMPTS_PER_HOUR:
        raise HTTPException(429, "Repository import limit reached. Try again later.")
    con.execute("INSERT INTO repo_import_attempts VALUES (?, ?)", (org, time.time()))
    _setup_credentials(con)
    if token:
        con.execute("""INSERT INTO repo_import_credentials VALUES (?, ?, ?, ?)
                    ON CONFLICT(org_id, host, repo) DO UPDATE SET encrypted_token=excluded.encrypted_token""",
                    (org, host, repo, model_catalog._cipher().encrypt(token.encode("ascii"))))
    saved = con.execute("""SELECT encrypted_token FROM repo_import_credentials
        WHERE org_id=? AND host=? AND repo=?""", (org, host, repo)).fetchone()
    return saved[0] if saved else None


def _import(who, sid, raw):
    metadata = {"host": None, "repo": None, "branch": None, "size": 0, "result": "rejected"}
    try:
        try:
            host, repo, branch, target, token = _input(raw)
        except (ValueError, RecursionError):
            raise HTTPException(422, "Invalid repository URL, branch, or token.") from None
        metadata.update(host=host, repo=repo, branch=branch)
        if not _download_slots.acquire(blocking=False):
            raise HTTPException(429, "Repository imports are busy. Try again later.")
        try:
            with workspaces.workspace(who, sid) as (con, scope, quota):
                saved = _admit(con, who.org_id, host, repo, token)
                before = workspaces.files(con, scope)
            try:
                token = model_catalog._cipher().decrypt(saved).decode("ascii") if saved else None
                with tempfile.TemporaryFile() as archive:
                    limit = min(MAX_ARCHIVE_BYTES, quota // 2 + 65536)
                    try:
                        metadata["size"] = repo_download.download(host, target, token, archive, limit)
                    except (KeyError, ValueError, OSError, http.client.HTTPException):
                        metadata["size"] = archive.tell()
                        raise
                    entries = repo_archive.unpack(archive, quota // 2)
            except (repo_download.DownloadTooLarge, TimeoutError):
                raise HTTPException(422, "Repository too large or too slow to download.") from None
            except (KeyError, ValueError, OSError, http.client.HTTPException, InvalidToken):
                raise HTTPException(422, "Repository archive could not be safely imported.") from None
            with workspaces.workspace(who, sid) as (con, scope, current_quota):
                if before != workspaces.files(con, scope):
                    raise HTTPException(409, "Workspace changed during import. Retry the import.")
                if sum(map(len, entries.values())) > current_quota // 2:
                    raise HTTPException(422, "Archive exceeds current workspace limits.")
                workspaces.replace(con, scope, entries)
            metadata["result"] = "imported"
        finally:
            _download_slots.release()
    except model_catalog.KeyUnavailable:
        raise HTTPException(503, "Repository credential storage is unavailable.") from None
    finally:
        audit.record("repo_import", who.email, org_id=who.org_id, chat=sid, **metadata)


@routes.post("/sessions/{sid}/workspace/repo", status_code=204)
async def import_repo(sid: str, request: Request, who=Depends(auth)):
    if not cloud_mode() or not cloud_git_import_enabled() or who.org_id == STAFF_ORG:
        raise HTTPException(404, "Repository import is unavailable.")
    try:
        content = await _body(request, 4096)
    except HTTPException:
        audit.record("repo_import", who.email, org_id=who.org_id, chat=sid,
                     host=None, repo=None, branch=None, size=0, result="rejected")
        raise
    await run_in_threadpool(_import, who, sid, content)


@routes.delete("/repo-credentials/token", status_code=204)
async def forget_repo_token(request: Request, who=Depends(auth)):
    if not cloud_mode() or who.org_id == STAFF_ORG:
        raise HTTPException(404, "Repository credentials are unavailable.")
    raw = await _body(request, 4096)
    try:
        body = json.loads(raw)
        if not isinstance(body, dict) or set(body) != {"url"} or not isinstance(body["url"], str):
            raise ValueError
        url = body["url"]
        if any(ord(char) <= 32 or ord(char) >= 127 for char in url):
            raise ValueError
        host, repo, _ = repo_download.repository(url, "main", enforce_allowlist=False)
    except (ValueError, RecursionError):
        raise HTTPException(422, "Invalid repository URL.") from None
    await run_in_threadpool(_forget_token, who, host, repo)


def _forget_token(who, host, repo):
    with closing(connect()) as con, con:
        _setup_credentials(con)
        con.execute("DELETE FROM repo_import_credentials WHERE org_id=? AND host=? AND repo=?",
                    (who.org_id, host, repo))
    audit.record("repo_token_forgotten", who.email, org_id=who.org_id, host=host, repo=repo)
