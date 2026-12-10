"""Resilience for server-managed model routes."""
from __future__ import annotations

import asyncio
import json
from collections import deque
from contextlib import aclosing
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

import litellm

from tosai.core import spend

from . import model_catalog, model_usage, provider_keys, staff_alerts

UNAVAILABLE = "The selected model route could not answer. Please try again shortly."


class PublishFailed(RuntimeError):
    pass


class RouteUnavailable(RuntimeError):
    pass


@dataclass
class Circuit:
    failures: deque = field(default_factory=deque)
    until: float = 0
    probing: bool = False


class Breakers:
    def __init__(self):
        self.states = {}
        self.lock = Lock()

    def admit(self, name):
        with self.lock:
            state = self.states.setdefault(name, Circuit())
            if state.until:
                if state.probing or monotonic() < state.until:
                    return None
                state.probing = True
            return state, state.probing

    def finish(self, name, lease, outcome):
        state, probe = lease
        with self.lock:
            if self.states.get(name) is not state:
                return
            if probe:
                state.probing = False
            elif state.until:
                return
            if outcome == "ok":
                if probe:
                    self.states.pop(name)
                return
            if outcome is None:
                return
            now = monotonic()
            while state.failures and state.failures[0] < now - 60:
                state.failures.popleft()
            state.failures.append(now)
            if probe or len(state.failures) >= 3 or outcome in {"credentials", "credit"}:
                state.until = now + 60
                state.probing = False


breakers = Breakers()


def failure(exc):
    status = getattr(exc, "status_code", None)
    if status in (401, 403):
        return "credentials"
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        body = body.get("error", body)
    code = getattr(exc, "code", None) or (body.get("code") if isinstance(body, dict) else None)
    if status == 402 or code in ("insufficient_quota", "insufficient_credits", "billing_hard_limit_reached"):
        return "credit"
    if status == 429:
        return "rate_limit"
    if isinstance(exc, TimeoutError) or status in (408, 504):
        return "timeout"
    if isinstance(exc, ValueError):
        return "invalid_reply"
    return "upstream_error"


async def response(params, messages, tools, ceiling, streaming, publish, *, style=False):
    from .answer_style import Normalizer

    cleaner = Normalizer() if style else None
    async with asyncio.timeout(params["timeout"]):
        reply = await litellm.acompletion(
            **params, messages=messages, tools=tools or None, max_tokens=ceiling, stream=streaming,
            **({"stream_options": {"include_usage": True}} if streaming else {}),
        )
        if streaming:
            chunks = []
            finish = None
            async with aclosing(reply):
                async for chunk in reply:
                    chunks.append(chunk)
                    for choice in chunk.choices:
                        if choice.index == 0:
                            finish = choice.finish_reason or finish
                            if choice.delta.content:
                                visible = cleaner.feed(choice.delta.content) if cleaner else choice.delta.content
                                if visible:
                                    await publish(visible)
            if finish is None:
                raise ValueError("Incomplete model stream")
            reply = litellm.stream_chunk_builder(chunks, messages=messages)
        message = reply.choices[0].message
        if cleaner and message.content is not None:
            tail = cleaner.feed("" if streaming else message.content, final=True)
            if tail and streaming:
                await publish(tail)
            message.content = cleaner.content
        calls = getattr(message, "tool_calls", None) or []
        if not calls and not (message.content or "").strip():
            raise ValueError("Empty model reply")
        if calls and (not tools or streaming and finish not in ("tool_calls", "function_call")):
            raise ValueError("Unexpected tool calls")
        for call in calls:
            if not isinstance(json.loads(call.function.arguments), dict):
                raise ValueError("Invalid tool arguments")
        return message, getattr(reply, "usage", None)


def continuation(prefix, text):
    # Match the longest exact overlap in linear time, even for repetitive output.
    pattern = list(text) + [None] + list(prefix)
    lengths = [0] * len(pattern)
    for index in range(1, len(pattern)):
        size = lengths[index - 1]
        while size and pattern[size] != pattern[index]:
            size = lengths[size - 1]
        lengths[index] = size + (pattern[size] == pattern[index])
    overlap = lengths[-1]
    return text[overlap:] if overlap >= 8 or overlap == len(prefix) else text


async def complete(chain, messages, tools, profile, ceiling, tokens, *, on_text=None,
                   on_resume=None, identity=None, health=False, attachments=False, style=False, require_spend_caps=False):
    started = monotonic()
    attempts = []
    answer = None
    refused = None
    shown = ""
    try:
        for entry in chain:
            provider = entry["provider_name"]
            model = entry["model"]
            circuit_name = (provider, entry["credential_id"]) if entry.get("credential_id") else provider
            resumed = bool(shown)
            prompt = messages
            if resumed:
                prompt = [*messages, {"role": "assistant", "content": shown},
                          {"role": "user", "content": "Continue the partial reply without repeating it."}]
            if tokens(prompt) + ceiling > entry["context_tokens"]:
                continue
            params = {key: entry[key] for key in ("model", "api_base", "api_key", "timeout")}
            params["num_retries"] = 0
            if entry.get("reasoning_effort"):
                params["reasoning_effort"] = entry["reasoning_effort"]
            for _ in range(1 if resumed else entry["num_retries"] + 1):
                circuit = breakers.admit(circuit_name)
                if circuit is None:
                    break
                outcome = None
                attempt_start = monotonic()
                usage = None
                emitted_chars = 0
                reservation = None

                async def publish(text):
                    nonlocal shown, emitted_chars
                    emitted_chars += len(text)
                    if not resumed:
                        shown += text
                        try:
                            await on_text(model, text)
                        except Exception as exc:
                            raise PublishFailed("Could not publish model text") from exc

                try:
                    with model_catalog.reserve(provider, entry["max_concurrent"]):
                        if not provider_keys.still_enabled(entry):
                            break
                        if not entry.get("local_provider"):
                            reservation = spend.reserve(identity, tokens(prompt), ceiling, entry, require_caps=require_spend_caps)
                        try:
                            message, usage = await response(params, prompt, None if resumed else tools, ceiling,
                                                            on_text is not None, publish, **({"style": True} if style else {}))
                            outcome = "ok"
                        except PublishFailed:
                            raise
                        except Exception as exc:
                            outcome = failure(exc)
                except model_catalog.ProviderBusy:
                    break
                except spend.SpendDenied as exc:
                    refused = exc
                    break
                finally:
                    spend.settle(reservation, usage, entry)
                    breakers.finish(circuit_name, circuit, outcome)
                    if outcome:
                        attempt = model_usage.attempt(entry, outcome, attempt_start, usage)
                        if attempt["input_tokens"] is None and (outcome == "ok" or emitted_chars or attachments):
                            attempt["estimated_input_tokens"] = tokens(prompt)
                        if attempt["output_tokens"] is None:
                            reply_chars = len(message.content or "") if outcome == "ok" else emitted_chars
                            attempt["estimated_output_tokens"] = (reply_chars + 3) // 4
                        attempts.append(attempt)
                if outcome == "ok":
                    if resumed:
                        extra = continuation(shown, message.content or "")
                        message.content = shown + extra
                        if on_resume:
                            await on_resume()
                        if extra:
                            await on_text(model, extra)
                    answer = len(attempts) - 1
                    return message, model
                if outcome in {"credentials", "credit"}:
                    await staff_alerts.report("Provider %s failed: %s", provider, outcome)
                if resumed:
                    await staff_alerts.report("Model continuation failed for route %s", profile)
                    raise RouteUnavailable(UNAVAILABLE)
                if shown or outcome in {"credentials", "credit"} or (entry.get("credential_id") and outcome == "rate_limit"):
                    break
        if refused is not None:
            raise refused
        if not health:
            await staff_alerts.report("All available model steps failed for route %s", profile)
        raise RouteUnavailable(UNAVAILABLE)
    finally:
        if identity is not None:
            model_usage.record(identity, profile, started, attempts, answer)
