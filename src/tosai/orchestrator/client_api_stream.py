"""Cancellation-safe bounded streaming for chat-only API replies."""
import asyncio
from contextlib import suppress
import json
import time

from tosai.core import plans

def envelope(completion_id, model, *, text=None, streaming=False, end=False):
    choice = {"index": 0, "finish_reason": "stop" if end or not streaming else None}
    if streaming:
        choice["delta"] = {"content": text} if text else {}
    else:
        choice["message"] = {"role": "assistant", "content": text}
    return {"id": completion_id, "created": int(time.time()), "model": model,
            "object": "chat.completion.chunk" if streaming else "chat.completion", "choices": [choice]}


async def stream(scope, public_model, identifier, active, complete):
    if scope.id in active:
        yield 'data: {"error":{"message":"A response is already in progress."}}\n\n'
        yield "data: [DONE]\n\n"
        return
    active.add(scope.id)
    pending = asyncio.Queue(16)

    async def publish(_model, text):
        await pending.put(envelope(identifier, public_model, text=text, streaming=True))

    async def generate():
        try:
            await complete(publish)
            await pending.put(envelope(identifier, public_model, streaming=True, end=True))
        except plans.QuotaExceeded as exc:
            await pending.put({"error": {"message": str(exc)}})
        except Exception:
            await pending.put({"error": {"message": "The selected model could not answer."}})
        await pending.put(None)

    task = asyncio.create_task(generate())
    try:
        while (item := await pending.get()) is not None:
            yield f"data: {json.dumps(item)}\n\n"
        yield "data: [DONE]\n\n"
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        active.discard(scope.id)
