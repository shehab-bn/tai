"""Authenticated, ephemeral voice requests."""
import asyncio
import struct
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from tosai.core import audit, media_quota, plans
from tosai.core.tenancy import connect

from . import paid_media
from .identity import auth
from .model_admin import platform_admin

routes = APIRouter()
MAX_SECONDS = 30
MAX_WAV = 44 + 48000 * 2 * MAX_SECONDS
_ACTIVE = 0


def wav_seconds(raw):
    if len(raw) < 46 or len(raw) > MAX_WAV:
        raise ValueError
    magic, size, wave, fmt, fmt_size, codec, channels, rate, byte_rate, alignment, bits, data, samples = struct.unpack(
        "<4sI4s4sIHHIIHH4sI", raw[:44])
    if (magic, wave, fmt, fmt_size, codec, channels, alignment, bits, data) != (
        b"RIFF", b"WAVE", b"fmt ", 16, 1, 1, 2, 16, b"data",
    ) or size != len(raw) - 8 or not 8000 <= rate <= 48000 or samples != len(raw) - 44 or samples % 2:
        raise ValueError
    if byte_rate != rate * 2 or not 0 < samples <= byte_rate * MAX_SECONDS:
        raise ValueError
    return samples / byte_rate


def check_feature(who, operation):
    if not who.id or not media_quota.enabled(plans.current(who.org_id), operation):
        raise HTTPException(403, "This feature is unavailable on your plan.")


def admit(who, operation):
    try:
        media_quota.admit(who.org_id, operation)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except plans.QuotaExceeded as exc:
        raise HTTPException(429, str(exc)) from None


@routes.post("/voice/transcribe")
async def transcribe(request: Request, who=Depends(auth)):
    global _ACTIVE
    check_feature(who, "transcribe")
    if _ACTIVE >= 4:
        raise HTTPException(429, "Voice uploads are busy. Try again shortly.")
    _ACTIVE += 1
    raw = bytearray()
    result = "refused"
    seconds = 0
    try:
        try:
            async with asyncio.timeout(12):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > MAX_WAV:
                        raise HTTPException(413, "Record at most 30 seconds of audio.")
                    raw.extend(chunk)
        except TimeoutError:
            raise HTTPException(408, "Audio upload timed out.") from None
        except ClientDisconnect:
            raise HTTPException(400, "Audio upload interrupted.") from None
        try:
            seconds = wav_seconds(raw)
        except ValueError:
            raise HTTPException(422, "Expected a mono WAV recording up to 30 seconds.") from None
        paid_media.require_priced_scope(who)
        admit(who, "transcribe")
        try:
            async with asyncio.timeout(25):
                text = await paid_media.adapter.transcribe(bytes(raw))
        except paid_media.MediaRefused as exc:
            raise HTTPException(422, str(exc)) from None
        except paid_media.MediaUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        except TimeoutError:
            raise HTTPException(504, "Transcription timed out.") from None
        result = "ok"
        return JSONResponse({"text": text}, headers={"Cache-Control": "no-store"})
    finally:
        _ACTIVE -= 1
        audit.record("voice_transcribe", who.email, org_id=who.org_id, bytes=len(raw),
                     seconds=round(seconds, 2), result=result)


@routes.get("/admin/image-costs")
def image_costs(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        media_quota.setup_costs(con)
        return [{"org_id": org, "estimated_micros": micros, "images": images} for org, micros, images in con.execute(
            "SELECT org_id,micros,images FROM image_cost_estimates WHERE day=?", (media_quota.day(),))]


@routes.get("/admin/media-usage")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        media_quota.setup(con)
        return [{"org_id": org, "operation": operation, "count": count} for org, operation, count in con.execute(
            "SELECT org_id,operation,count FROM paid_media_usage WHERE day=?", (media_quota.day(),))]
