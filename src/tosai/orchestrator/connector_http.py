"""Pinned HTTPS for stateless JSON MCP providers.

Only a dedicated, independently confined worker should use this transport.
"""
import json
import os
import re
import time

from .repo_download import PinnedHTTPS, _pin, _remaining
from .web_download import target

MAX_REPLY = 65536
PROTOCOL = "2025-03-26"


def destination(url):
    parsed = target(url)
    allowed = {part.strip().lower() for part in os.getenv("TOSAI_CONNECTOR_HOSTS", "").split(",") if part.strip()}
    if (parsed.hostname not in allowed or not re.search(r"[a-z]", parsed.hostname or "")
            or parsed.query or parsed.path.startswith("//")):
        raise ValueError("Connector must use an allowlisted HTTPS host without URL credentials or query.")
    return parsed


def _post(parsed, pin, deadline, payload, credential, *, notification=False):
    connection = PinnedHTTPS(parsed.hostname, pin, deadline)
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Accept-Encoding": "identity", "MCP-Protocol-Version": PROTOCOL}
    if credential:
        headers["Authorization"] = f"Bearer {credential}"
    try:
        connection.request("POST", parsed.path or "/", body=json.dumps(payload).encode(), headers=headers)
        with connection.getresponse() as response:
            if response.getheader("Mcp-Session-Id"):
                raise ValueError("Stateful MCP sessions are unavailable.")
            if notification and response.status == 202:
                return None
            if (response.status != 200 or response.getheader("Content-Type", "").split(";", 1)[0] != "application/json"
                    or response.getheader("Content-Encoding", "identity") != "identity"):
                raise ValueError("Unsupported connector response.")
            content = response.read(MAX_REPLY + 1)
            _remaining(deadline)
            if len(content) > MAX_REPLY:
                raise ValueError("Connector response is too large.")
            message = json.loads(content)
            if not isinstance(message, dict) or message.get("id") != payload.get("id") or "result" not in message:
                raise ValueError("Connector call did not return a result.")
            return message["result"]
    finally:
        connection.finish()


def invoke(url, tool, arguments, credential):
    parsed = destination(url)
    config = os.getenv("TOSAI_WEB_BLOCKED_CIDRS")
    if not config:
        raise ValueError("Connector egress is not configured.")
    deadline = time.monotonic() + 12
    pin = _pin(parsed.hostname, deadline, config=config, ipv4_only=True)
    rpc = {"jsonrpc": "2.0"}
    welcome = _post(parsed, pin, deadline, {
        **rpc, "id": 1, "method": "initialize", "params": {
            "protocolVersion": PROTOCOL, "capabilities": {},
            "clientInfo": {"name": "TosAI", "version": "1"},
        },
    }, credential)
    if not isinstance(welcome, dict) or welcome.get("protocolVersion") != PROTOCOL:
        raise ValueError("Unsupported MCP protocol version.")
    _post(parsed, pin, deadline, {**rpc, "method": "notifications/initialized"}, credential, notification=True)
    output = _post(parsed, pin, deadline, {
        **rpc, "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments},
    }, credential)
    if not isinstance(output, dict) or output.get("isError"):
        raise ValueError("Connector rejected the call.")
    return output
