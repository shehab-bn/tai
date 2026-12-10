import asyncio
import json
from contextlib import aclosing

import pytest
from fastapi import HTTPException
from litellm import ModelResponseStream

from tosai.orchestrator import event_stream, router, state
from tosai.orchestrator.agent import Session


@pytest.mark.asyncio
async def test_live_frames_replay_and_revalidate():
    state.initialize()
    session = Session(user="alice")
    state.create(session)
    state.start(session.id, "hello")
    authorized = True

    def authorize():
        if not authorized:
            raise HTTPException(401)

    async with aclosing(event_stream.frames(session.id, 1, authorize)) as frames:
        assert await anext(frames) == 'id: 1\ndata: {"events": [], "next": 1, "busy": true}\n\n'
        waiting = asyncio.create_task(anext(frames))
        await asyncio.sleep(0)
        assert not waiting.done()
        delta = {"type": "assistant_delta", "text": "hi"}
        state.append(session.id, delta)
        event_stream.notify(session.id)
        frame = await asyncio.wait_for(waiting, timeout=1)
        assert frame.startswith("id: 2\n")
        assert json.loads(frame.splitlines()[1].removeprefix("data: "))["events"] == [delta]
        authorized = False
        event_stream.notify(session.id)
        with pytest.raises(StopAsyncIteration):
            await anext(frames)


def chunk(delta, finish_reason=None):
    return ModelResponseStream(
        id="test-completion", model="test",
        choices=[{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    )


@pytest.mark.asyncio
async def test_model_emits_text_before_completion_and_assembles_tool_calls(monkeypatch):
    pieces = []

    async def on_text(model, text):
        pieces.append((model, text))

    async def completion(**kwargs):
        assert kwargs["stream"] is True

        async def stream():
            yield chunk({"role": "assistant", "content": "Let me "})
            assert pieces == [("test", "Let me ")]
            yield chunk({"content": "check."})
            yield chunk({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                         "function": {"name": "infra_run", "arguments": '{"command":'}}]})
            yield chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"uptime"}'}}]})
            yield chunk({}, "tool_calls")

        return stream()

    monkeypatch.setattr(router, "cfg", lambda: {"profiles": {"default": [{"model": "test"}]}})
    monkeypatch.setattr(router.litellm, "acompletion", completion)
    message, model = await router.complete([], [], on_text=on_text)
    assert model == "test"
    assert pieces == [("test", "Let me "), ("test", "check.")]
    assert message.content == "Let me check."
    assert message.tool_calls[0].id == "call_1"
    assert message.tool_calls[0].function.name == "infra_run"
    assert json.loads(message.tool_calls[0].function.arguments) == {"command": "uptime"}


@pytest.mark.asyncio
@pytest.mark.parametrize("emit_text", [True, False])
async def test_incomplete_stream_only_falls_back_before_text(monkeypatch, emit_text):
    models = []
    pieces = []

    async def on_text(model, text):
        pieces.append(text)

    async def completion(**kwargs):
        models.append(kwargs["model"])

        async def stream():
            if kwargs["model"] == "backup":
                yield chunk({"content": "backup"}, "stop")
            elif emit_text:
                yield chunk({"content": "partial"})

        return stream()

    monkeypatch.setattr(router, "cfg", lambda: {"profiles": {
        "default": [{"model": "test"}, {"model": "backup"}],
    }})
    monkeypatch.setattr(router.litellm, "acompletion", completion)
    if emit_text:
        with pytest.raises(RuntimeError, match="Model stream interrupted"):
            await router.complete([], [], on_text=on_text)
        assert models == ["test"]
        assert pieces == ["partial"]
    else:
        message, model = await router.complete([], [], on_text=on_text)
        assert (model, message.content) == ("backup", "backup")
        assert models == ["test", "backup"]
