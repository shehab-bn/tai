"""Narrow adapter for official paid media endpoints."""
import base64
import json
import os
from typing import Protocol

import httpx
from fastapi import HTTPException

from tosai.core import spend

from . import model_catalog, provider_keys

OPENAI = model_catalog.OFFICIAL_ENDPOINTS["openai"]


class MediaUnavailable(RuntimeError):
    pass


class MediaRefused(RuntimeError):
    pass


class MediaAdapter(Protocol):
    async def transcribe(self, wav: bytes) -> str: ...
    async def speak(self, text: str) -> bytes: ...
    async def image(self, prompt: str, cap: int) -> bytes: ...


def require_priced_scope(who):
    try:
        spend.require_paid((who.org_id, who.email))
    except spend.SpendDenied as exc:
        raise HTTPException(429, str(exc)) from None


class OpenAIMedia:
    async def request(self, path: str, cap: int, **options):
        try:
            spend.require_paid()
        except spend.SpendDenied as exc:
            raise MediaUnavailable(str(exc)) from None
        name = os.getenv("TOSAI_PAID_MEDIA_PROVIDER", "")
        if not any(row["name"] == name and row["kind"] == "openai" and row["enabled"]
                   for row in model_catalog.providers()):
            raise MediaUnavailable("An official paid media provider is not configured.")
        try:
            entry = model_catalog.probe_entry(name, "gpt-4o-mini-transcribe")
            if entry["api_base"] != OPENAI or not entry["model"].startswith("openai/") or entry["api_key"] == "local-no-key":
                raise MediaUnavailable("An official paid media provider is not configured.")
            headers = {"Authorization": f"Bearer {entry['api_key']}", "Accept-Encoding": "identity"}
            with model_catalog.reserve(name, entry["max_concurrent"]):
                if not provider_keys.still_enabled(entry):
                    raise MediaUnavailable("The media credential is unavailable.")
                async with httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False) as client:
                    async with client.stream("POST", OPENAI + path, headers=headers, **options) as response:
                        if response.status_code == 429:
                            raise MediaUnavailable("The media provider is rate limiting requests. Try again shortly.")
                        if response.status_code in {400, 403, 422}:
                            raise MediaRefused("The media provider declined this request.")
                        response.raise_for_status()
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise MediaUnavailable("The media provider returned an unsupported encoding.")
                        chunks = bytearray()
                        async for chunk in response.aiter_raw(chunk_size=65536):
                            if len(chunks) + len(chunk) > cap:
                                raise MediaUnavailable("The media provider response exceeded its size limit.")
                            chunks.extend(chunk)
                        return bytes(chunks)
        except (KeyError, model_catalog.KeyUnavailable, model_catalog.ProviderBusy, httpx.HTTPError):
            raise MediaUnavailable("The media provider is unavailable.") from None

    async def transcribe(self, wav: bytes) -> str:
        result = await self.request("/audio/transcriptions", 32768,
                                    data={"model": "gpt-4o-mini-transcribe", "response_format": "json"},
                                    files={"file": ("recording.wav", wav, "audio/wav")})
        try:
            text = json.loads(result)["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > 8000:
                raise ValueError
            return text
        except (TypeError, ValueError, KeyError):
            raise MediaUnavailable("The media provider returned an invalid transcript.") from None

    async def speak(self, text: str) -> bytes:
        return await self.request("/audio/speech", 2 * 1024 * 1024, json={
            "model": "gpt-4o-mini-tts", "voice": "alloy", "input": text, "response_format": "mp3",
        })

    async def image(self, prompt: str, cap: int) -> bytes:
        result = await self.request("/images/generations", cap * 4 // 3 + 65536, json={
            "model": "gpt-image-1", "prompt": prompt, "n": 1,
            "size": "1024x1024", "output_format": "png",
        })
        try:
            value = json.loads(result)["data"]
            if not isinstance(value, list) or len(value) != 1:
                raise ValueError
            image = base64.b64decode(value[0]["b64_json"], validate=True)
            if not image or len(image) > cap:
                raise ValueError
            return image
        except (TypeError, ValueError, KeyError):
            raise MediaUnavailable("The media provider returned an invalid or oversized image.") from None


adapter: MediaAdapter = OpenAIMedia()
