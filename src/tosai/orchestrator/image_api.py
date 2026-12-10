"""Human-triggered image generation through the official paid media adapter."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tosai.core import audit, media_quota

from . import attachment_content, attachment_store, event_stream, paid_media, voice_api, workspace_runner
from .identity import auth

routes = APIRouter()
_active = 0


class ImagePrompt(BaseModel, extra="forbid"):
    prompt: str = Field(min_length=1, max_length=2000)


@routes.post("/sessions/{sid}/generated-image", status_code=201)
async def generate(sid: str, body: ImagePrompt, who=Depends(auth)):
    global _active
    voice_api.check_feature(who, "image")
    if _active >= 4:
        raise HTTPException(429, "Image generation is busy. Try again shortly.")
    _active += 1
    outcome = "refused"
    size = 0
    try:
        with attachment_store.owned(who, sid) as (con, _):
            plan = attachment_store.limits(con, who.org_id)
        attachment_store.cipher()
        if workspace_runner.configuration() is None:
            raise HTTPException(503, "Image parser unavailable. Set up the offline sandbox image.")
        try:
            attachment_content._reject_secret(body.prompt)
        except HTTPException:
            raise HTTPException(422, "Image prompt appears to contain credentials.") from None
        prompt = body.prompt.strip()
        if not prompt:
            raise HTTPException(422, "An image prompt is required.")
        voice_api.admit(who, "image")
        limit = plan.attachment_file_bytes
        try:
            async with asyncio.timeout(90):
                paid_media.require_priced_scope(who)
                raw = await paid_media.adapter.image(prompt, limit)
        except paid_media.MediaRefused as exc:
            raise HTTPException(422, str(exc)) from None
        except paid_media.MediaUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        except TimeoutError:
            raise HTTPException(504, "Image generation timed out.") from None
        media_quota.record_image_cost(who.org_id, plan.image_cost_micros)
        size = len(raw)
        if not raw or size > limit or attachment_content.sniff(raw) != "PNG":
            raise HTTPException(422, "The provider did not return a supported PNG within your file limit.")
        clean, extracted, mime = await asyncio.to_thread(attachment_content.prepare, raw, "PNG", limit, who.org_id)
        voice_api.check_feature(who, "image")

        def authorize(con):
            from tosai.core import plans

            if not media_quota.enabled(plans.assigned(con, who.org_id), "image"):
                raise HTTPException(403, "Image generation is unavailable on your plan.")
            if not con.execute("SELECT 1 FROM users WHERE id=? AND org_id=? AND disabled=0",
                               (who.id, who.org_id)).fetchone():
                raise HTTPException(403, "Image generation is unavailable for this account.")

        result = await asyncio.to_thread(attachment_store.save, who, sid,
                                         [("generated-image.png", mime, "image", clean, extracted)],
                                         authorize=authorize, generated=True)
        event_stream.notify(sid, who.org_id)
        outcome = "ok"
        return result[0]
    finally:
        _active -= 1
        audit.record("image_generation", who.email, org_id=who.org_id, session=sid,
                     bytes=size, result=outcome)
