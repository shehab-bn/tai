"""Authenticated file operations for a chat's coding workspace."""
from difflib import unified_diff

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from . import workspace_archive as archive, workspaces
from .identity import auth

routes = APIRouter(prefix="/sessions/{sid}/workspace")
DOWNLOAD_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


async def _body(request, limit):
    buffer = bytearray()
    async for chunk in request.stream():
        if len(buffer) + len(chunk) > limit:
            raise HTTPException(413, "Upload too large.")
        buffer.extend(chunk)
    return bytes(buffer)


def _path(path):
    try:
        return archive.valid_path(path)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@routes.put("")
def create(sid: str, who=Depends(auth)):
    with workspaces.workspace(who, sid, create=True):
        return {"ok": True}


@routes.get("")
def listing(sid: str, who=Depends(auth)):
    with workspaces.workspace(who, sid) as (con, scope, _):
        return [{"path": path, "bytes": len(content)} for path, (_, content)
                in workspaces.files(con, scope).items() if content is not None]


@routes.get("/file")
def read(sid: str, path: str, who=Depends(auth)):
    with workspaces.workspace(who, sid) as (con, scope, _):
        _, content = workspaces.files(con, scope).get(_path(path), (None, None))
        if content is None:
            raise HTTPException(404, "No such workspace file.")
        return Response(content, media_type="application/octet-stream",
                        headers={**DOWNLOAD_HEADERS, "Content-Disposition": "attachment"})


def _edit(who, sid, path, content):
    try:
        with workspaces.workspace(who, sid) as (con, scope, quota):
            workspaces.edit(con, scope, quota, _path(path), content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@routes.put("/file", status_code=204)
async def write(sid: str, path: str, request: Request, who=Depends(auth)):
    content = await _body(request, archive.MAX_FILE_BYTES)
    await run_in_threadpool(_edit, who, sid, path, content)


@routes.delete("/file", status_code=204)
def delete(sid: str, path: str, who=Depends(auth)):
    _edit(who, sid, path, None)


@routes.get("/diff")
def diff(sid: str, path: str, who=Depends(auth)):
    with workspaces.workspace(who, sid) as (con, scope, _):
        entries = workspaces.files(con, scope)
        path = _path(path)
        if path not in entries:
            raise HTTPException(404, "No such workspace file.")
        original, content = entries[path]
    if original == content:
        return {"diff": "", "binary": False}
    try:
        base, current = [(value or b"").decode().splitlines(keepends=True) for value in (original, content)]
    except UnicodeDecodeError:
        return {"diff": "", "binary": True}
    if max(len(base), len(current)) > 2000:
        raise HTTPException(413, "File has too many lines to diff.")
    return {"diff": "".join(unified_diff(base, current, path if original is not None else "/dev/null",
                                        path if content is not None else "/dev/null")), "binary": False}


def _import(who, sid, content):
    try:
        with workspaces.workspace(who, sid) as (con, scope, quota):
            workspaces.replace(con, scope, archive.unpack(content, quota // 2))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@routes.put("/archive", status_code=204)
async def upload(sid: str, request: Request, who=Depends(auth)):
    content = await _body(request, archive.MAX_ARCHIVE_BYTES)
    await run_in_threadpool(_import, who, sid, content)


@routes.get("/archive")
def download(sid: str, who=Depends(auth)):
    with workspaces.workspace(who, sid) as (con, scope, _):
        files = {path: content for path, (_, content) in workspaces.files(con, scope).items() if content is not None}
    return Response(archive.pack(files), media_type="application/zip",
                    headers={**DOWNLOAD_HEADERS, "Content-Disposition": 'attachment; filename="workspace.zip"'})
