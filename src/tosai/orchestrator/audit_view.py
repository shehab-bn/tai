"""Read-only filters for the admin audit view."""

from datetime import date, datetime, time, timezone

from tosai.core import audit
from tosai.core.tenancy import STAFF_ORG

_EVENT_RISKS = {"read": "read", "write": "change", "restart": "change"}


def matching_records(
    user: str, server: str, risk: str | None, start: date | None, end: date | None, *, org_id: int = STAFF_ORG
) -> list[dict]:
    since = datetime.combine(start, time.min, timezone.utc).timestamp() if start else float("-inf")
    until = datetime.combine(end, time.min, timezone.utc).timestamp() + 86400 if end else float("inf")

    records = []
    for record in audit.tail(None, org_id=org_id):
        if user and record.get("actor") != user:
            continue
        args = record.get("args")
        target = args.get("server") if isinstance(args, dict) else None
        if server and server not in (record.get("server"), target):
            continue
        if risk and record.get("risk", _EVENT_RISKS.get(record["event"])) != risk:
            continue
        if since <= record["ts"] < until:
            records.append(record)
    return records
