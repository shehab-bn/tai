"""mcp-infra — diagnostics, file edits and service restarts over SSH.

Hosts come only from the server registry. Auth is SSH agent / keys, host keys
are checked against ~/.ssh/known_hosts. Every call passes core.guard.gate:
read commands run directly, anything else needs a signed approval token."""
from __future__ import annotations

import posixpath
import re
import time
from typing import Annotated

import asyncssh
from fastmcp import FastMCP
from pydantic import Field

from tosai.core import audit
from tosai.core.guard import gate
from tosai.core.registry import get_server, load_servers
from tosai.core.settings import load_yaml

mcp = FastMCP("infra")
MAX_OUT = 20_000
_UNIT = re.compile(r"^[A-Za-z0-9@._\-]+$")

Approval = Annotated[str | None, Field(description="Human approval token. Leave empty; the host fills it in after approval.")]


def _trim(s: str) -> str:
    return s if len(s) <= MAX_OUT else s[:MAX_OUT] + f"\n…[truncated {len(s) - MAX_OUT} chars]"


async def _connect(server_id: str) -> asyncssh.SSHClientConnection:
    s = get_server(server_id)
    return await asyncssh.connect(
        s.host, port=s.port, username=s.user,
        connect_timeout=15, keepalive_interval=30,
        # known_hosts defaults to ~/.ssh/known_hosts — never disable it.
    )


async def _exec(server_id: str, command: str, timeout: int) -> dict:
    async with await _connect(server_id) as conn:
        r = await conn.run(command, check=False, timeout=timeout)
    return {"exit_code": r.exit_status, "stdout": _trim(str(r.stdout or "")), "stderr": _trim(str(r.stderr or ""))}


@mcp.tool(annotations={"readOnlyHint": True})
def list_servers() -> list[dict]:
    """List servers TosAI may connect to (id, host, role)."""
    return [{"id": s.id, "name": s.name, "host": s.host, "port": s.port, "role": s.role} for s in load_servers().values()]


@mcp.tool
async def run_command(
    server: Annotated[str, Field(description="Server id from list_servers")],
    command: str,
    timeout: int = 60,
    approval: Approval = None,
) -> dict:
    """Run a shell command. Read-only allowlisted commands run at once;
    anything else waits for human approval."""
    args = {"server": server, "command": command, "timeout": timeout, "approval": approval}
    actor = gate("infra", "run_command", args)
    t = time.time()
    try:
        res = await _exec(server, command, timeout)
    except (OSError, asyncssh.Error) as e:
        audit.record("error", actor, tool="run_command", server=server, command=command, error=str(e))
        raise
    audit.record("exec", actor, tool="run_command", server=server, command=command,
                 exit_code=res["exit_code"], secs=round(time.time() - t, 2))
    return res


@mcp.tool(annotations={"readOnlyHint": True})
async def read_file(server: str, path: str, max_bytes: int = 200_000) -> dict:
    """Read a text file from a server (SFTP)."""
    gate("infra", "read_file", {"server": server, "path": path})
    if "/etc/shadow" in path or path.endswith("authorized_keys"):
        raise PermissionError("refused: sensitive path")
    async with await _connect(server) as conn, conn.start_sftp_client() as sftp:
        async with sftp.open(path, "rb") as f:
            data = await f.read(max_bytes)
    audit.record("read", "agent", tool="read_file", server=server, path=path, bytes=len(data))
    return {"path": path, "content": data.decode("utf-8", "replace")}


def _writable(path: str) -> bool:
    norm = posixpath.normpath(path)
    if norm != path.rstrip("/") or ".." in path.split("/"):
        return False
    return any(norm.startswith(p) for p in load_yaml("policy.yaml").get("writable_paths", []))


@mcp.tool
async def write_file(server: str, path: str, content: str, approval: Approval = None) -> dict:
    """Write a file (after approval). The old file is kept as <path>.tosai-bak-<ts>."""
    args = {"server": server, "path": path, "content": content, "approval": approval}
    actor = gate("infra", "write_file", args)
    if not _writable(path):
        raise PermissionError(f"{path} is outside policy writable_paths")
    backup = None
    async with await _connect(server) as conn, conn.start_sftp_client() as sftp:
        if await sftp.exists(path):
            backup = f"{path}.tosai-bak-{int(time.time())}"
            await sftp.copy(path, backup)
        async with sftp.open(path, "w") as f:
            await f.write(content)
    audit.record("write", actor, tool="write_file", server=server, path=path, bytes=len(content), backup=backup)
    return {"path": path, "backup": backup, "bytes": len(content)}


@mcp.tool(annotations={"readOnlyHint": True})
async def service_status(server: str, unit: str) -> dict:
    """systemctl status for one unit."""
    if not _UNIT.match(unit):
        raise ValueError("bad unit name")
    gate("infra", "service_status", {"server": server, "unit": unit})
    return await _exec(server, f"systemctl status --no-pager -l {unit}", 30)


@mcp.tool
async def restart_service(server: str, unit: str, approval: Approval = None) -> dict:
    """Restart a systemd unit (after approval), then report its state."""
    if not _UNIT.match(unit):
        raise ValueError("bad unit name")
    actor = gate("infra", "restart_service", {"server": server, "unit": unit, "approval": approval})
    res = await _exec(server, f"systemctl restart {unit} && systemctl is-active {unit}", 90)
    audit.record("restart", actor, tool="restart_service", server=server, unit=unit, exit_code=res["exit_code"])
    return res


def main() -> None:
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
