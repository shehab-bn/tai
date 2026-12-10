"""Server-side gate every MCP tool goes through before doing anything."""
from __future__ import annotations

from . import approval, audit
from .tenancy import STAFF_ORG
from .policy import Risk, check_role
from .risk import assess


def gate(server: str, tool: str, args: dict, *, org_id: int = STAFF_ORG) -> str:
    """Raise PermissionError unless the call may run. Returns the actor."""
    v = assess(tool, args)
    if not v.allowed:
        audit.record("denied", "policy", org_id=org_id, server=server, tool=tool, args=args, reason=v.reason)
        raise PermissionError(f"refused by policy: {v.reason}")
    if v.risk == Risk.READ:
        return "agent"
    try:
        approver, role = approval.verify(args.get("approval"), tool, args)
    except PermissionError as e:
        audit.record("denied", "policy", org_id=org_id, server=server, tool=tool, args=args, reason=str(e))
        raise
    if (deny := check_role(role, v.risk)) is not None:
        audit.record("denied", approver, org_id=org_id, server=server, tool=tool, args=args, reason=deny.reason)
        raise PermissionError(deny.reason)
    return approver
