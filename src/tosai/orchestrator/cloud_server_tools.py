"""Expose fixed Cloud diagnostics and service restarts through human approval."""
from uuid import UUID

from tosai.core import plans
from tosai.core.settings import cloud_mode
from tosai.core.tenancy import STAFF_ORG
from tosai.servers.client_destinations import check_destination, ssh_enabled
from tosai.servers.client_limits import LimitReached
from tosai.servers.client_ssh import registration_for
from tosai.servers.cloud_operations import (
    SERVICE_PATTERN, TOOL, Diagnostic, approval_args, check_restart, run_diagnostic,
)

DEFINITION = {
    "type": "function",
    "function": {
        "name": TOOL,
        "description": "Request human approval for a fixed diagnostic or allowlisted service restart on a registered server UUID. Service operations require a literal .service unit name. Verify status before requesting a retry of an uncertain restart.",
        "parameters": {
            "type": "object",
            "properties": {
                "server_id": {"type": "string", "format": "uuid"},
                "service": {"type": "string", "pattern": f"^{SERVICE_PATTERN}$"},
                "operation": {"type": "string", "enum": [item.value for item in Diagnostic]},
            },
            "required": ["server_id", "operation"],
            "additionalProperties": False,
        },
    },
}


def available(session):
    if not cloud_mode() or session.org_id == STAFF_ORG or not ssh_enabled():
        return False
    plan = plans.current(session.org_id)
    return bool(plan and "own-server" in plan.tools)


async def dispatch(session, args, approve):
    if not available(session):
        return "Server diagnostics are unavailable in this chat."
    if not isinstance(args, dict) or not {"server_id", "operation"} <= args.keys() <= {"server_id", "operation", "service"}:
        return "Invalid diagnostic inputs."
    try:
        server_id = UUID(str(args["server_id"]))
        operation = Diagnostic(args["operation"])
        service = args.get("service")
        if "service" in args and not isinstance(service, str):
            return "Invalid diagnostic inputs."
        scope = approval_args(session.org_id, server_id, operation, service)
    except (TypeError, ValueError):
        return "Invalid diagnostic inputs."
    try:
        _, registration = registration_for(session.org_id, server_id)
        if registration is None:
            return "Server not found."
        check_destination(registration[0])
        if operation == Diagnostic.SERVICE_RESTART:
            check_restart(session.org_id, server_id, service)
    except PermissionError as error:
        return str(error)
    if not all(registration[3:]):
        return "A confirmed host key and organization credential are required."

    async def execute(token):
        try:
            return await run_diagnostic(session.org_id, server_id, operation, token, service=service)
        except (PermissionError, RuntimeError, LimitReached) as error:
            return str(error)

    return await approve(session, TOOL, scope, execute)
