"""Organization-scoped admission for web requests."""
from contextlib import closing
from datetime import datetime, timezone

from . import plans
from .tenancy import connect


LIMITS = {"search": "web_searches_per_day", "page": "web_pages_per_day"}


def enabled(org_id: int) -> bool:
    with closing(connect()) as con:
        plan = plans.assigned(con, org_id)
        return plan is not None and plan.web_tools


def admit(org_id: int, operation: str) -> None:
    field = LIMITS[operation]
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plan = plans.assigned(con, org_id)
        if plan is None or not plan.web_tools:
            raise plans.QuotaExceeded("Web tools are disabled on your organization's plan.")
        day = datetime.now(timezone.utc).date().isoformat()
        con.execute("""CREATE TABLE IF NOT EXISTS web_daily_usage (
            org_id INTEGER NOT NULL REFERENCES orgs(id), day TEXT NOT NULL,
            operation TEXT NOT NULL, count INTEGER NOT NULL,
            PRIMARY KEY (org_id, day, operation))""")
        if not getattr(plan, field):
            raise plans.QuotaExceeded(f"Daily web {operation} limit reached.")
        updated = con.execute("""INSERT INTO web_daily_usage VALUES (?, ?, ?, 1)
            ON CONFLICT(org_id, day, operation) DO UPDATE SET count = count + 1
            WHERE count < ?""", (org_id, day, operation, getattr(plan, field)))
        if not updated.rowcount:
            raise plans.QuotaExceeded(f"Daily web {operation} limit reached.")


def daily_totals() -> dict[str, int]:
    totals = dict.fromkeys(LIMITS, 0)
    day = datetime.now(timezone.utc).date().isoformat()
    with closing(connect()) as con:
        if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'web_daily_usage'").fetchone():
            totals.update(con.execute(
                "SELECT operation, SUM(count) FROM web_daily_usage WHERE day = ? GROUP BY operation", (day,),
            ))
    return totals
