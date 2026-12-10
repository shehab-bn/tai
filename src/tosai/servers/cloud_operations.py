"""Fixed Cloud diagnostics and approved service restarts. The caller supplies authenticated org scope with an optional test transport."""
import re
from contextlib import closing
from collections.abc import Awaitable, Callable
from enum import StrEnum
from uuid import UUID

from tosai.core import audit
from tosai.core.guard import gate
from tosai.core.policy import Risk, check_role, classify_command
from tosai.core.tenancy import connect

TOOL = "cloud_server_diagnostic"


class RestartOutcomeUnknown(RuntimeError):
    """SSH did not establish the outcome of a dispatched restart."""


class Diagnostic(StrEnum):
    SERVICE_RESTART = "service_restart"
    UPTIME = "uptime"
    DISK_USAGE = "disk_usage"
    SERVICE_STATUS = "service_status"
    SERVICE_LOGS = "service_logs"
    MEMORY_USAGE = "memory_usage"
    PROCESS_SNAPSHOT = "process_snapshot"
    LISTENING_SOCKETS = "listening_sockets"


_COMMANDS = {
    Diagnostic.SERVICE_RESTART: ("systemctl", "restart", "--"),
    Diagnostic.UPTIME: ("uptime",),
    Diagnostic.DISK_USAGE: ("df", "-P", "/"),
    Diagnostic.SERVICE_STATUS: ("systemctl", "status", "--no-pager", "--"),
    Diagnostic.SERVICE_LOGS: ("journalctl", "--no-pager", "-n", "200", "-u"),
    Diagnostic.MEMORY_USAGE: ("free", "-m"),
    Diagnostic.PROCESS_SNAPSHOT: ("top", "-bn1"),
    Diagnostic.LISTENING_SOCKETS: ("ss", "-tlnp"),
}


SERVICE_OPERATIONS = {Diagnostic.SERVICE_STATUS, Diagnostic.SERVICE_LOGS, Diagnostic.SERVICE_RESTART}
SERVICE_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,119}[.]service"


def _command(operation: Diagnostic, service: str | None) -> tuple[str, ...]:
    command = _COMMANDS[operation]
    if operation in SERVICE_OPERATIONS:
        if not isinstance(service, str) or not re.fullmatch(SERVICE_PATTERN, service):
            raise ValueError("Expected a literal systemd .service unit name.")
        return (*command, service)
    if service is not None:
        raise ValueError("This diagnostic takes no service argument.")
    return command


def is_diagnostic_command(command: tuple[str, ...], *, allow_restart: bool = False) -> bool:
    for operation, prefix in _COMMANDS.items():
        if operation == Diagnostic.SERVICE_RESTART and not allow_restart:
            continue
        if operation in SERVICE_OPERATIONS:
            if (len(command) == len(prefix) + 1 and command[:-1] == prefix
                    and re.fullmatch(SERVICE_PATTERN, command[-1])):
                return True
        elif command == prefix:
            return True
    return False


def approval_args(
    org_id: int, server_id: UUID, operation: Diagnostic, service: str | None = None,
) -> dict:
    """Construct the exact scope a trusted approval handler must sign."""
    if type(org_id) is not int or org_id < 1 or not isinstance(server_id, UUID):
        raise ValueError("Invalid organization or server identifier.")
    operation = Diagnostic(operation)
    return {
        "org_id": org_id,
        "server_id": str(server_id),
        "operation": operation.value,
        "command": " ".join(_command(operation, service)),
    }


def check_restart(org_id, server_id, service, actor=None):
    from tosai.orchestrator.client_servers import setup_servers

    with closing(connect()) as con:
        setup_servers(con)
        if not con.execute("""SELECT 1 FROM client_restart_services
            WHERE org_id = ? AND server_id = ? AND service = ?""",
            (org_id, str(server_id), service)).fetchone():
            raise PermissionError("Service is not allowlisted for restart on this server.")
        if actor is not None:
            user = con.execute("SELECT role, disabled FROM users WHERE org_id = ? AND email = ?",
                               (org_id, actor)).fetchone()
            if not user or user[1] or check_role(user[0], Risk.CHANGE) is not None:
                raise PermissionError("Approver is no longer eligible to restart this service.")


async def run_diagnostic(
    org_id: int,
    server_id: UUID,
    operation: Diagnostic,
    token: str | None,
    *,
    service: str | None = None,
    execute: Callable[[int, UUID, tuple[str, ...]], Awaitable[str]] | None = None,
) -> str:
    operation = Diagnostic(operation)
    args = approval_args(org_id, server_id, operation, service)
    fields = {
        "org_id": org_id,
        "server": str(server_id),
        "tool": TOOL,
        "command": args["command"],
    }
    restart = operation == Diagnostic.SERVICE_RESTART
    expected_risk = Risk.CHANGE if restart else Risk.READ
    if classify_command(args["command"]).risk != expected_risk:
        audit.record("denied", "policy", **fields)
        raise PermissionError("Service restart is blocked by policy." if restart else
                              "Cloud diagnostic must be allowed as read-only by policy.")

    # Read-only diagnostics also require a CHANGE-level human approval.
    actor = gate(str(server_id), TOOL, {**args, "approval": token}, org_id=org_id)
    audit.record("attempt", actor, **fields)
    try:
        command = _command(operation, service)
        if restart:
            check_restart(org_id, server_id, service, actor)
        if execute is None:
            from .client_ssh import execute as ssh_execute
            if restart:
                result = await ssh_execute(org_id, server_id, command, before_restart=lambda: check_restart(
                    org_id, server_id, service, actor))
            else:
                result = await ssh_execute(org_id, server_id, command)
        else:
            result = await execute(org_id, server_id, command)
    except RestartOutcomeUnknown:
        audit.record("unknown", actor, **fields)
        raise
    except Exception:
        audit.record("error", actor, **fields)
        raise
    audit.record("exec", actor, **fields)
    if operation == Diagnostic.PROCESS_SNAPSHOT:
        return "\n".join(result.splitlines()[:10])
    return result
