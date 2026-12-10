"""Tenant-scoped records for managed model requests."""
import json
import time
from contextlib import closing

from tosai.core.tenancy import connect


def attempt(entry, outcome, started, usage):
    input_tokens = getattr(usage, "prompt_tokens", None)
    output_tokens = getattr(usage, "completion_tokens", None)
    cost = None
    if input_tokens is not None and output_tokens is not None:
        cost = (input_tokens * entry["input_cost"] + output_tokens * entry["output_cost"]) / 1_000_000
    return {
        **({"credential_label": entry["credential_label"], "credential_id": entry["credential_id"]}
           if entry.get("credential_id") else {}),
        "provider": entry["provider_name"], "model": entry["model"], "outcome": outcome,
        "latency_ms": round((time.monotonic() - started) * 1000),
        "input_tokens": input_tokens, "output_tokens": output_tokens, "cost": cost,
    }


def record(identity, route, started, attempts, answer):
    org_id, user = identity
    with closing(connect()) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS ai_usage (
            id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
            user TEXT NOT NULL, route TEXT NOT NULL, created REAL NOT NULL,
            latency_ms INTEGER NOT NULL, attempts TEXT NOT NULL, answer INTEGER
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS org_usage_time ON ai_usage(org_id, created)")
        con.execute("""INSERT INTO ai_usage
            (org_id, user, route, created, latency_ms, attempts, answer) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (org_id, user, route, time.time(), round((time.monotonic() - started) * 1000),
             json.dumps(attempts), answer))
