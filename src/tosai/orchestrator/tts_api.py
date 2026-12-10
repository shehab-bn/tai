"""Read a finalized answer aloud without storing audio on disk."""
import asyncio
import hashlib
import json
from collections import OrderedDict
from contextlib import closing
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from tosai.core import audit
from tosai.core.tenancy import connect

from . import paid_media, voice_api
from .attachment_content import _reject_secret
from .identity import auth

routes = APIRouter()
_TTL = 120
_MAX_CACHE = 8
_AUDIO_LIMIT = 2 * 1024 * 1024
_cache = OrderedDict()
_active = set()


class ReadAnswer(BaseModel, extra="forbid"):
    index: int = Field(ge=0, le=100000)


def answer(who, sid, index):
    with closing(connect()) as con:
        row = con.execute("""SELECT e.event FROM api_events e
            JOIN api_chats c ON c.id=e.chat_id AND c.org_id=e.org_id
            WHERE c.id=? AND c.org_id=? AND c.user=? ORDER BY e.id LIMIT 1 OFFSET ?
        """, (sid, who.org_id, who.email, index)).fetchone()
    if not row:
        raise HTTPException(404, "Answer unavailable.")
    event = json.loads(row[0])
    if event["type"] != "assistant" or event.get("private") or not event.get("text"):
        raise HTTPException(404, "Answer unavailable.")
    text = event["text"]
    if len(text) > 4000:
        raise HTTPException(413, "Read aloud supports answers up to 4,000 characters.")
    try:
        _reject_secret(text)
    except HTTPException:
        raise HTTPException(422, "This answer appears to contain credentials.") from None
    return text


@routes.post("/sessions/{sid}/read-aloud")
async def speak(sid: str, body: ReadAnswer, who=Depends(auth)):
    voice_api.check_feature(who, "speak")
    result = "refused"
    size = 0
    try:
        text = answer(who, sid, body.index)
        key = who.org_id, who.id, sid, body.index, hashlib.sha256(text.encode()).digest()
        now = monotonic()
        for entry, (expires, _) in list(_cache.items()):
            if expires <= now:
                _cache.pop(entry, None)
        cached = _cache.get(key)
        if not cached and (key in _active or len(_active) >= 4):
            raise HTTPException(429, "Speech is busy. Try again shortly.")
        voice_api.admit(who, "speak")
        if cached:
            audio = cached[1]
            _cache.move_to_end(key)
            result = "cached"
        else:
            paid_media.require_priced_scope(who)
            _active.add(key)
            try:
                async with asyncio.timeout(25):
                    audio = await paid_media.adapter.speak(text)
                if (not isinstance(audio, bytes) or not 3 <= len(audio) <= _AUDIO_LIMIT
                        or not (audio.startswith(b"ID3") or audio[0] == 255 and audio[1] & 0xE0 == 0xE0)):
                    raise paid_media.MediaUnavailable("The media provider returned invalid audio.")
            except paid_media.MediaRefused as exc:
                raise HTTPException(422, str(exc)) from None
            except paid_media.MediaUnavailable as exc:
                raise HTTPException(503, str(exc)) from None
            except TimeoutError:
                raise HTTPException(504, "Speech timed out.") from None
            finally:
                _active.remove(key)
            if len(_cache) >= _MAX_CACHE:
                _cache.popitem(last=False)
            deadline = monotonic() + _TTL
            _cache[key] = deadline, audio

            def discard():
                if (current := _cache.get(key)) is not None and current[0] == deadline:
                    _cache.pop(key, None)

            asyncio.get_running_loop().call_later(_TTL, discard)
            result = "ok"
        size = len(audio)
        return Response(audio, media_type="audio/mpeg",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    finally:
        audit.record("voice_read_aloud", who.email, org_id=who.org_id, session=sid,
                     index=body.index, bytes=size, result=result)
