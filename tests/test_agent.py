"""End-to-end through real MCP dispatch (in-memory) with a scripted model."""
import json
from types import SimpleNamespace as NS

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from tosai.core import audit
from tosai.orchestrator import agent as agent_mod
from tosai.orchestrator import router
from tosai.servers.infra import mcp as infra


def _call(name, args):
    return NS(id="c1", function=NS(name=name, arguments=json.dumps(args)))


def scripted(*steps):
    """Fake router.complete: yields a tool call, then a final answer."""
    it = iter(steps)

    async def complete(messages, tools, profile="default"):
        step = next(it)
        if isinstance(step, str):
            return NS(content=step, tool_calls=None), "fake"
        return NS(content=None, tool_calls=[step]), "fake"
    return complete


async def test_server_refuses_change_without_token():
    async with Client(infra) as c:
        with pytest.raises(ToolError, match="approval token"):
            await c.call_tool("run_command", {"server": "dead", "command": "systemctl restart nginx"})
        with pytest.raises(ToolError, match="refused by policy"):
            await c.call_tool("run_command", {"server": "dead", "command": "rm -rf /"})


async def test_model_cannot_forge_approval():
    async with Client(infra) as c:
        with pytest.raises(ToolError, match="malformed|signature"):
            await c.call_tool("run_command", {"server": "dead", "command": "reboot", "approval": "x.y"})


@pytest.mark.parametrize("approve,expect", [(False, "DECLINED"), (True, "ERROR")])
async def test_agent_approval_flow(monkeypatch, approve, expect):
    seen = []

    async def approver(req):
        seen.append(req)
        return approve, "tester"

    monkeypatch.setattr(router, "complete", scripted(
        _call("run_command", {"server": "dead", "command": "systemctl restart nginx"}), "done"))
    monkeypatch.setattr(router, "compact", lambda m: _aid(m))
    s = agent_mod.Session(role="operator")
    async with agent_mod.Agent(approver, client=Client(infra)) as a:
        assert await a.send(s, "restart nginx") == "done"
    tool_msg = [m for m in s.messages if m["role"] == "tool"][0]["content"]
    assert seen and seen[0].risk == "change"
    assert expect in tool_msg
    if approve:
        # passed the gate and failed only at SSH (port 1) — not a PermissionError
        assert "approval" not in tool_msg.lower()
    assert audit.verify()[0]


async def test_viewer_cannot_request_change(monkeypatch):
    async def approver(req):
        raise AssertionError("viewer should never reach approval")

    monkeypatch.setattr(router, "complete", scripted(
        _call("run_command", {"server": "dead", "command": "systemctl restart nginx"}), "ok"))
    monkeypatch.setattr(router, "compact", lambda m: _aid(m))
    s = agent_mod.Session(role="viewer")
    async with agent_mod.Agent(approver, client=Client(infra)) as a:
        await a.send(s, "restart nginx")
    assert "REFUSED" in [m for m in s.messages if m["role"] == "tool"][0]["content"]


def test_approval_param_hidden_from_model():
    import asyncio

    async def go():
        async with Client(infra) as c:
            return agent_mod.to_openai_tools(await c.list_tools())
    tools = asyncio.run(go())
    for t in tools:
        assert "approval" not in t["function"]["parameters"]["properties"]


async def _aid(m):
    return m


@pytest.mark.asyncio
@pytest.mark.parametrize("token_offset", [-1, 1])
async def test_agent_compacts_at_configured_token_limit(monkeypatch, token_offset):
    limits = router.cfg()["limits"]
    threshold = limits["compact_at_tokens"]
    keep = limits["keep_recent_messages"]
    session = agent_mod.Session()
    older = {"role": "user", "content": "Earlier diagnostic findings"}
    recent = [{"role": "user", "content": f"Message {i}"} for i in range(keep - 1)]
    session.messages.extend([older, *recent])
    prompt = "What did we find?"
    tail = [*recent, {"role": "user", "content": prompt}]
    original = [session.messages[0], older, *tail]
    summaries = []

    def count_tokens(messages):
        assert messages == original
        return threshold + token_offset

    async def summarize(**kwargs):
        summaries.append(kwargs["messages"][0]["content"])
        return NS(choices=[NS(message=NS(content="Earlier diagnostics summarized."))])

    async def complete(messages, tools, profile):
        if token_offset < 0:
            assert summaries == []
            assert messages == original
        else:
            assert len(summaries) == 1
            assert older["content"] in summaries[0]
            assert tail[0]["content"] not in summaries[0]
            assert messages == [
                original[0],
                {"role": "user", "content":
                 "[Summary of earlier conversation]\nEarlier diagnostics summarized."},
                *tail,
            ]
        return NS(content="Done.", tool_calls=None), "fake"

    async def approve(request):
        pytest.fail("Compaction should never request tool approval")

    monkeypatch.setattr(router, "count_tokens", count_tokens)
    monkeypatch.setattr(router.litellm, "acompletion", summarize)
    monkeypatch.setattr(router, "complete", complete)

    async with agent_mod.Agent(approve, client=Client(infra)) as agent:
        assert await agent.send(session, prompt) == "Done."


@pytest.mark.asyncio
async def test_cloud_prompt_replaces_legacy_prompt_in_existing_chat(monkeypatch):
    session = agent_mod.Session(org_id=2)
    session.messages.append({"role": "user", "content": "Earlier question"})

    async def complete(messages, tools, profile, **options):
        assert messages[0] == {"role": "system", "content": agent_mod.CLOUD_SYSTEM_PROMPT}
        for internal in ("Toshost", "infra_", "browser_", "media_"):
            assert internal not in messages[0]["content"]
        assert messages[1]["content"] == "Earlier question"
        return NS(content="Done.", tool_calls=None), "fake"

    monkeypatch.setattr(router, "complete", complete)
    monkeypatch.setattr(router, "count_tokens", lambda _: 0)

    async def approve(request):
        pytest.fail("A plain chat turn should not require approval")

    await agent_mod.Agent(approve, enable_tools=False).send(session, "New question")
