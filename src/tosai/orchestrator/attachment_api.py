"""Shared web and native attachment endpoints with bounded uploads."""
import asyncio
import csv
import io
from itertools import islice
import hashlib
import json
from functools import partial
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from python_multipart.exceptions import MultipartParseError
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.datastructures import UploadFile

from tosai.core import audit

from . import analysis_chat, analysis_inputs, attachment_content as content, attachment_store as store
from .device_api import chat_auth, recheck_attachment_device
from .identity import auth

routes = APIRouter(prefix="/sessions/{sid}")
_UPLOADS = asyncio.Semaphore(2)
_BODY_TIMEOUT_SECONDS = 30
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox"}


def _record(who, sid, event, kind, size, result):
    audit.record(event, who.email, org_id=who.org_id,
                 chat=sid if re.fullmatch(r"[a-f0-9]{12}", sid) else None,
                 kind=kind, size=size, result=result)


class _Parser(MultiPartParser):
    # Keep transient request bodies off disk. The request iterator bounds the batch.
    spool_max_size = 50 * 1024**2 + 65536

    async def parse(self):
        try:
            return await super().parse()
        except (MultipartParseError, asyncio.CancelledError) as exc:
            for file in self._files_to_close_on_error:
                file.close()
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise MultiPartException("Malformed multipart upload.") from None


async def _bounded(request, cap):
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > cap:
                raise MultiPartException("Attachment request exceeds your plan's upload limit.")
            yield chunk
    except Exception as exc:
        if isinstance(exc, MultiPartException):
            raise
        raise MultiPartException("Attachment upload interrupted.") from None


def _limits(who, sid):
    with store.owned(who, sid) as (con, _):
        return store.limits(con, who.org_id)


def _prepare(who, name, raw, fmt, plan):
    content.validate_name(name)
    limit = plan.attachment_text_bytes if fmt == "TEXT" else plan.attachment_file_bytes
    if fmt == "XLSX":
        if not analysis_chat.available(who.org_id):
            raise HTTPException(422, "Spreadsheet uploads require Staff data analysis.")
        if len(raw) > limit:
            raise HTTPException(413, "Attachment exceeds your plan's file limit.")
        try:
            analysis_inputs.validate_dataset(name, raw, scan=content._reject_secret)
        except ValueError:
            raise HTTPException(422, "Invalid spreadsheet. Check the dataset limits and remove macros and external links.") from None
        return name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "dataset", raw, ""
    clean, text, mime = content.prepare(raw, fmt, limit, who.org_id)
    kind = "text" if fmt == "TEXT" else "pdf" if fmt == "PDF" else "image"
    return name, mime, kind, clean, text


@routes.post("/attachments", status_code=201)
async def upload(sid: str, request: Request, who=Depends(chat_auth)):
    kind, size = "unknown", 0
    form = None
    acquired = False
    try:
        plan = await run_in_threadpool(_limits, who, sid)
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "multipart/form-data":
            raise HTTPException(415, "Send attachments as multipart files.")
        if _UPLOADS.locked():
            raise HTTPException(429, "Uploads are busy. Try again shortly.")
        await _UPLOADS.acquire()
        acquired = True
        await run_in_threadpool(store.admit, who, sid, 1)
        cap = plan.attachment_files_per_message * max(plan.attachment_file_bytes, plan.attachment_text_bytes)
        try:
            async with asyncio.timeout(_BODY_TIMEOUT_SECONDS):
                form = await _Parser(
                    request.headers, _bounded(request, cap + 65536),
                    max_files=plan.attachment_files_per_message, max_fields=0,
                ).parse()
        except TimeoutError:
            raise HTTPException(408, "Attachment upload timed out.") from None
        except MultiPartException as exc:
            message = exc.message
            status = 413 if "limit" in message or "Too many" in message else 422
            raise HTTPException(status, "Invalid attachment upload or upload limit exceeded.") from None
        items = form.multi_items()
        if not items or any(field != "files" or not isinstance(file, UploadFile) for field, file in items):
            raise HTTPException(422, "Send at least one files entry.")
        if len(items) > 1:
            await run_in_threadpool(store.admit, who, sid, len(items) - 1)
        receipt_key = request.headers.get("idempotency-key")
        if receipt_key is not None and not re.fullmatch(r"[A-Za-z0-9_-]{22,128}", receipt_key):
            raise HTTPException(422, "Invalid upload retry key.")
        authorize = partial(recheck_attachment_device, request=request, expected=who)
        files = []
        manifest = []
        for _, file in items:
            raw = await file.read(max(plan.attachment_file_bytes, plan.attachment_text_bytes) + 1)
            fmt = ("XLSX" if (file.filename or "").lower().endswith(".xlsx")
                   and raw.startswith(b"PK\x03\x04") else content.sniff(raw))
            kind, size = ({"TEXT": "text", "PDF": "pdf", "XLSX": "dataset"}.get(fmt, "image")), file.size
            content.validate_name(file.filename)
            limit = plan.attachment_text_bytes if fmt == "TEXT" else plan.attachment_file_bytes
            if len(raw) > limit:
                raise HTTPException(413, "Attachment exceeds your plan's file limit.")
            manifest.append((file.filename, hashlib.sha256(raw).hexdigest()))
            files.append((file.filename, raw, fmt))
        fingerprint = hashlib.sha256(json.dumps(manifest).encode()).hexdigest()
        replay = await run_in_threadpool(store.replay, who, sid, receipt_key, fingerprint, authorize)
        if replay is not None:
            return replay
        attachments = [await run_in_threadpool(_prepare, who, name, raw, fmt, plan)
                       for name, raw, fmt in files]
        return await run_in_threadpool(store.save, who, sid, attachments,
                                       receipt_key=receipt_key, fingerprint=fingerprint, authorize=authorize)
    except HTTPException as exc:
        _record(who, sid, "attachment_upload", kind, size, f"rejected_{exc.status_code}")
        raise
    finally:
        try:
            if form is not None:
                await form.close()
        finally:
            if acquired:
                _UPLOADS.release()


@routes.get("/attachments")
def metadata(sid: str, ids: list[str] = Query(min_length=1, max_length=5), who=Depends(chat_auth)):
    with store.owned(who, sid) as (con, scope):
        rows = con.execute(
            f"""SELECT id, name, mime, kind, size, generated_attachments.attachment_id
                FROM chat_attachments LEFT JOIN generated_attachments ON generated_attachments.attachment_id=chat_attachments.id
                WHERE org_id=? AND chat_id=? AND user=? AND id IN ({','.join('?' for _ in ids)})""",
            (*scope, *ids),
        )
        items = {
            row[0]: {**dict(zip(("id", "name", "mime", "kind", "size"), row[:5])),
                     **({"generated": True} if row[5] else {})} for row in rows
        }
    return [items[aid] for aid in ids if aid in items]


@routes.get("/attachments/{aid}")
def download(sid: str, aid: str, preview: bool = False, who=Depends(chat_auth)):
    with store.owned(who, sid) as (con, scope):
        name, mime, raw = store.get(con, scope, aid, download=True)
    if preview:
        if (name, mime) not in {("result.csv", "text/csv"), ("result.txt", "text/plain")}:
            raise HTTPException(404, "Attachment preview is unavailable.")
        text = raw.decode("utf-8-sig")
        if mime == "text/csv":
            rows = csv.reader(io.StringIO(text), strict=True)
            result = {"rows": [[cell[:120] for cell in row[:8]] for row in islice(rows, 10)]}
        else:
            result = {"text": text[:2000]}
        return JSONResponse(result, headers=_HEADERS)
    return Response(raw, media_type=mime, headers={
        **_HEADERS, "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
    })


@routes.delete("/attachments/{aid}", status_code=204)
def delete(sid: str, aid: str, who=Depends(chat_auth)):
    kind, size = "unknown", 0
    try:
        with store.owned(who, sid, write=True) as (con, scope):
            kind, size = store.get(con, scope, aid)
            con.execute("DELETE FROM chat_attachments WHERE org_id=? AND chat_id=? AND user=? AND id=?",
                        (*scope, aid))
    except HTTPException as exc:
        _record(who, sid, "attachment_delete", kind, size, f"rejected_{exc.status_code}")
        raise
    _record(who, sid, "attachment_delete", kind, size, "deleted")


@routes.delete("", status_code=204)
def delete_chat(sid: str, who=Depends(auth)):
    with store.owned(who, sid, write=True) as (con, scope):
        org_id, _, owner = scope
        if con.execute("SELECT busy FROM api_chats WHERE org_id=? AND id=? AND user=?", scope).fetchone()[0]:
            raise HTTPException(409, "Wait for the chat response to finish before deleting it.")
        removed = con.execute("""SELECT kind, size FROM chat_attachments
                                  WHERE org_id=? AND chat_id=? AND user=?""", scope).fetchall()
        delete_chat_rows(con, org_id, sid, owner)
        audit.record_in(con, "chat_deleted", who.email, org_id=org_id, session=sid, attachments=len(removed))
    for kind, size in removed:
        _record(who, sid, "attachment_delete", kind, size, "chat_deleted")


def delete_chat_rows(con, org_id, sid, owner):
    # The caller holds a write transaction and checked ownership and idle state.
    con.execute("DELETE FROM api_approvals WHERE org_id=? AND chat_id=?", (org_id, sid))
    con.execute("DELETE FROM api_events WHERE org_id=? AND chat_id=?", (org_id, sid))
    con.execute("DELETE FROM api_chats WHERE org_id=? AND id=? AND user=?", (org_id, sid, owner))
