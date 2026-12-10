"""Server registry: the only hosts mcp-infra may SSH into.

Reads `.localhost-dashboard/servers.json` (id, host, ssh "ssh -p 1722 root@1.2.3.4").
Passwords are never stored here; SSH auth is agent/key only."""
from __future__ import annotations

import json
import shlex
from dataclasses import dataclass

from .settings import cloud_mode, registry_path


@dataclass(frozen=True)
class Server:
    id: str
    name: str
    host: str
    port: int
    user: str
    role: str = ""


def _parse_ssh(cmd: str, fallback_host: str, fallback_user: str) -> tuple[str, int, str]:
    host, port, user = fallback_host, 22, fallback_user or "root"
    if not cmd:
        return host, port, user
    parts = shlex.split(cmd)
    i = 1 if parts and parts[0] == "ssh" else 0
    while i < len(parts):
        p = parts[i]
        if p == "-p" and i + 1 < len(parts):
            port = int(parts[i + 1]); i += 2; continue
        if p == "-l" and i + 1 < len(parts):
            user = parts[i + 1]; i += 2; continue
        if p.startswith("-"):
            # flags with a value we don't care about
            i += 2 if p in ("-i", "-o", "-J", "-F") else 1
            continue
        if "@" in p:
            user, host = p.split("@", 1)
        else:
            host = p
        i += 1
    return host, port, user


def load_servers() -> dict[str, Server]:
    if cloud_mode():
        return {}
    path = registry_path()
    if not path.exists():
        return {}
    raw = json.loads(path.read_text())
    out: dict[str, Server] = {}
    for s in raw.get("servers", []):
        sid = s.get("id")
        if not sid:
            continue
        host, port, user = _parse_ssh(s.get("ssh", ""), s.get("host", ""), s.get("user", "root"))
        if not host:
            continue
        out[sid] = Server(sid, s.get("name", sid), host, port, user, s.get("role", ""))
    return out


def get_server(server_id: str) -> Server:
    servers = load_servers()
    if server_id not in servers:
        raise KeyError(f"unknown server '{server_id}' (not in registry {registry_path()})")
    return servers[server_id]
