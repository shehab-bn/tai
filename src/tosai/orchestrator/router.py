"""LLM routing: one OpenAI-shaped call, many backends, ordered fallback,
plus context compaction."""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Awaitable, Callable
from contextlib import aclosing

import litellm

from tosai.core import plans, spend
from tosai.core.settings import load_yaml
from . import attachment_prompt, fallback, model_catalog, web_tools

log = logging.getLogger("tosai.router")
litellm.suppress_debug_info = True

MANAGED_PREFIX = model_catalog.PREFIX
CLIENT_PROFILE = MANAGED_PREFIX + "local"


def cfg() -> dict:
    return load_yaml("models.yaml")


def limits() -> dict:
    return cfg().get("limits", {})


def _kwargs(entry: dict) -> dict:
    kw = {"model": entry["model"]}
    if entry.get("api_base"):
        kw["api_base"] = entry["api_base"]
    if entry.get("api_key_env"):
        kw["api_key"] = os.environ.get(entry["api_key_env"], "")
    if not kw.get("api_key") and str(entry.get("api_base", "")).startswith(("http://127.0.0.1", "http://localhost")):
        kw["api_key"] = "local-no-key"  # local routers ignore it; LiteLLM insists on one
    return kw


def _attachment_entries(profile, images, tools):
    if profile.startswith(MANAGED_PREFIX):
        chain = model_catalog.route_entries(profile.removeprefix(MANAGED_PREFIX), tools=tools)
    else:
        chain = [
            {**entry, "api_base": None, "api_key": None, **_kwargs(entry),
             "provider_name": entry["model"],
             "timeout": entry.get("timeout", 60), "num_retries": 0,
             "context_tokens": entry.get("context_tokens", 128_000),
             "max_concurrent": 8, "input_cost": 0, "output_cost": 0}
            for entry in cfg().get("profiles", {}).get(profile, [])
        ]
    return [entry for entry in chain if not images or
            (entry.get("vision") is True and entry.get("max_images", 0) >= images)]


def require_attachment_route(profile, org_id, images, *, tools=False, strict_route=False):
    plan = plans.current(org_id)
    allowed = set(plan.routes) if plan else None
    selected = "default" if profile == CLIENT_PROFILE and allowed and "default" in allowed else profile
    if allowed is not None and selected not in allowed:
        raise fallback.RouteUnavailable("This model route is unavailable on your organization's plan.")
    chain = _attachment_entries(profile, images, tools)
    if chain:
        return profile, chain
    if images:
        for route in (() if strict_route else model_catalog.available_routes()):
            candidate = route["profile"]
            if candidate != profile and (allowed is None or candidate in allowed):
                entries = _attachment_entries(candidate, images, tools)
                if entries:
                    return candidate, entries
        raise fallback.RouteUnavailable(
            "This model can't read these images. Pick an image-capable route on your plan "
            "or attach fewer images."
        )
    raise fallback.RouteUnavailable(fallback.UNAVAILABLE)


async def complete(
    messages: list[dict], tools: list[dict] | None, profile: str = "default",
    *, on_text: Callable[[str, str], Awaitable[None]] | None = None,
    identity: tuple[int, str] | None = None, on_resume=None, tier=None, style=False,
):
    """Return (message, model_used). Tries each model in the profile."""
    def tier_entries(chain):
        if tier is None:
            return chain
        return [{**entry, "timeout": min(entry["timeout"], tier.timeout),
                 "context_tokens": min(entry["context_tokens"], tier.context_budget),
                 **({"reasoning_effort": tier.reasoning_effort} if tier.reasoning_effort else {})}
                for entry in chain]

    output = {"max_tokens": tier.max_output_tokens} if tier else {}
    if style:
        output["style"] = True
    attachments = [message["content"] for message in messages
                   if isinstance(message.get("content"), list)]
    if attachments:
        if identity is None:
            raise fallback.RouteUnavailable("Attachments require an authenticated chat.")
        images = sum(attachment_prompt.image_count(parts) for parts in attachments)
        selected, chain = require_attachment_route(profile, identity[0], images, tools=bool(tools),
                                                   **({"strict_route": True} if tier else {}))
        return await managed_complete(tier_entries(chain), messages, tools, selected, on_text=on_text,
                                      identity=identity, on_resume=on_resume, attachments=True, **output)
    managed = profile.startswith(MANAGED_PREFIX)
    if managed:
        chain = model_catalog.route_entries(profile.removeprefix(MANAGED_PREFIX), tools=bool(tools))
        return await managed_complete(tier_entries(chain), messages, tools, profile, on_text=on_text,
                                      identity=identity, on_resume=on_resume, **output)
    chain = cfg().get("profiles", {}).get(profile)
    return await _complete_chain(messages, tools, profile, chain, on_text=on_text, **({"style": True} if style else {}))


async def _complete_chain(messages, tools, profile, chain, *, on_text=None, style=False):
    from .answer_style import Normalizer
    if not chain:
        raise ValueError(f"unknown model profile '{profile}'")
    paused = None
    for entry in chain:
        published = False
        model = entry["model"]
        cleaner = Normalizer() if style else None
        try:
            if model.split("/", 1)[0] not in {"ollama", "ollama_chat", "hosted_vllm"}:
                spend.require_paid()
            params = _kwargs(entry)
            resp = await litellm.acompletion(
                messages=messages,
                tools=tools or None,
                max_tokens=limits().get("max_output_tokens", 4096),
                stream=on_text is not None,
                **params,
            )
            if on_text is not None:
                chunks = []
                finish_reason = None
                async with aclosing(resp):
                    async for chunk in resp:
                        chunks.append(chunk)
                        for choice in chunk.choices:
                            if choice.index != 0:
                                continue
                            finish_reason = choice.finish_reason or finish_reason
                            if choice.delta.content:
                                visible = cleaner.feed(choice.delta.content) if cleaner else choice.delta.content
                                if visible:
                                    published = True
                                    await on_text(model, visible)
                if finish_reason is None:
                    raise RuntimeError("Model stream ended before completion.")
                resp = litellm.stream_chunk_builder(chunks, messages=messages)
                if resp.choices[0].message.tool_calls and finish_reason not in ("tool_calls", "function_call"):
                    raise RuntimeError("Model stream did not finish its tool calls.")
            message = resp.choices[0].message
            if cleaner and message.content is not None:
                tail = cleaner.feed("" if on_text else message.content, final=True)
                if tail and on_text:
                    await on_text(model, tail)
                message.content = cleaner.content
            return message, model
        except spend.SpendDenied as exc:
            paused = exc
        except Exception as e:  # noqa: BLE001 — any backend failure → next model
            log.warning("Legacy model attempt failed (%s).", fallback.failure(e))
            if published:
                raise RuntimeError("Model stream interrupted.") from None
    if paused is not None:
        raise paused
    raise fallback.RouteUnavailable(fallback.UNAVAILABLE)


async def managed_complete(chain, messages, tools, profile, *, max_tokens=None, **options):
    ceiling = max_tokens or limits().get("max_output_tokens", 4096)

    return await fallback.complete(chain, messages, tools, profile, ceiling,
                                   lambda prompt: request_tokens(prompt, tools), **options)


def request_tokens(messages, tools):
    schemas = [{"role": "system", "content": json.dumps(tools)}] if tools else []
    return count_tokens(messages) + (count_tokens(schemas) if schemas else 0)


async def probe(entries: list[dict], *, health=False) -> str:
    _, model = await managed_complete(
        entries, [{"role": "user", "content": "Reply with OK."}], None, "probe", max_tokens=32, health=health,
    )
    return model


def count_tokens(messages: list[dict]) -> int:
    if any(isinstance(message.get("content"), list) for message in messages):
        plain = [message for message in messages if not isinstance(message.get("content"), list)]
        return count_tokens(plain) + sum(
            attachment_prompt.input_estimate(message["content"]) + 4
            for message in messages if isinstance(message.get("content"), list)
        )
    try:
        return litellm.token_counter(model="gpt-4o", messages=messages)
    except Exception:  # noqa: BLE001
        return len(json.dumps(messages)) // 4


async def compact(
    messages: list[dict], *, managed_profile: str | None = None, identity=None, extra_tokens=0,
) -> list[dict]:
    """Replace older turns with a summary once past compact_at_tokens.
    Keeps the system prompt and the most recent messages verbatim."""
    lim = limits()
    if count_tokens(messages) + extra_tokens < lim.get("compact_at_tokens", 90_000):
        return messages
    keep = lim.get("keep_recent_messages", 12)
    system, rest = messages[:1], messages[1:]
    if len(rest) <= keep:
        return messages
    old, recent = rest[:-keep], rest[-keep:]
    # Never start the kept tail with a tool result whose call was summarised away.
    while recent and recent[0].get("role") == "tool":
        old.append(recent.pop(0))
    transcript = "\n".join(f"{m['role']}: {str(m.get('content') or m.get('tool_calls'))[:2000]}" for m in old)
    prompt = [{"role": "user", "content":
               "Summarise this ops-agent transcript for the agent's own memory. Keep server ids, "
               "commands run, findings, files changed, approvals given/denied, and open questions.\n\n" + transcript}]
    web_derived = any(message.get("web_derived") for message in old)
    if web_derived:
        prompt = [
            {"role": "system", "content": web_tools.INSTRUCTION},
            {"role": "user", "content": "Summarise the earlier conversation for context.\n"
             + web_tools.fenced(transcript)},
        ]
    if managed_profile:
        chain = model_catalog.route_entries(managed_profile.removeprefix(MANAGED_PREFIX), tools=False)
        message, _ = await managed_complete(chain, prompt, None, managed_profile, max_tokens=1500, identity=identity)
    else:
        entry = {
            "model": cfg().get("compaction_model", "anthropic/claude-haiku-5-5"),
            "api_base": cfg().get("compaction_api_base"),
            "api_key_env": cfg().get("compaction_api_key_env"),
        }
        if entry["model"].split("/", 1)[0] not in {"ollama", "ollama_chat", "hosted_vllm"}:
            spend.require_paid()
        resp = await litellm.acompletion(**_kwargs(entry), messages=prompt, max_tokens=1500)
        message = resp.choices[0].message
    summary = {"role": "user", "content": f"[Summary of earlier conversation]\n{message.content}"}
    if web_derived:
        summary["web_derived"] = True
    from . import personalization

    if any(turn.get(personalization.MARKER) for turn in old):
        summary[personalization.MARKER] = True
    refs = [aid for turn in old if turn["role"] == "user" for aid in turn.get("attachment_ids", ())]
    if refs:
        summary["attachment_ids"] = list(dict.fromkeys(reversed(refs)))[::-1]
    return system + [summary] + recent
