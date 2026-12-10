"""Append-only SQLite audit chain with a read-only legacy JSONL prefix.

Each record carries the SHA-256 of the previous record, so editing or
deleting a past line breaks `verify()`. Secrets are redacted before write."""
from __future__ import annotations

import hashlib
import json
import re
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from .settings import data_dir
from .tenancy import STAFF_ORG, connect

GENESIS = "0" * 64
_SECRET_KEYS = re.compile(r"(pass(word)?|secret|token|api[_-]?key|authorization|cookie|approval)", re.I)
_SECRET_VALS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]


def log_path(org_id: int = STAFF_ORG) -> Path:
    if type(org_id) is not int or org_id < 1:
        raise ValueError("Invalid audit organization")
    filename = "audit.jsonl" if org_id == STAFF_ORG else f"audit-org-{org_id}.jsonl"
    return data_dir() / filename


def redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if _SECRET_KEYS.search(str(k)) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        for pat in _SECRET_VALS:
            obj = pat.sub("[REDACTED]", obj)
        return obj
    return obj


def _hash(rec: dict) -> str:
    return hashlib.sha256(json.dumps(rec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _legacy(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def record_in(con, event: str, actor: str, *, org_id: int = STAFF_ORG, **fields: Any) -> dict:
    """Append inside the caller's SQLite write transaction."""
    if not con.in_transaction:
        raise RuntimeError("Audit append requires a write transaction")
    path = log_path(org_id)
    con.execute("""CREATE TABLE IF NOT EXISTS audit_events (
        seq INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, entry TEXT NOT NULL
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS audit_org_seq ON audit_events(org_id, seq)")
    row = con.execute("SELECT entry FROM audit_events WHERE org_id=? ORDER BY seq DESC LIMIT 1",
                      (org_id,)).fetchone()
    if row:
        prev = json.loads(row[0])["hash"]
    else:
        old = _legacy(path)
        prev = old[-1]["hash"] if old else GENESIS
    rec = {"ts": time.time(), "event": event, "actor": actor, "prev": prev,
           **redact(fields), "org_id": org_id}
    rec["hash"] = _hash(rec)
    con.execute("INSERT INTO audit_events(org_id, entry) VALUES (?, ?)",
                (org_id, json.dumps(rec, sort_keys=True)))
    return rec


def record(event: str, actor: str, *, org_id: int = STAFF_ORG, **fields: Any) -> dict:
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        return record_in(con, event, actor, org_id=org_id, **fields)


def _records(org_id: int) -> list[dict]:
    records = _legacy(log_path(org_id))
    with closing(connect()) as con:
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='audit_events'").fetchone():
            records.extend(json.loads(entry) for entry, in con.execute(
                "SELECT entry FROM audit_events WHERE org_id=? ORDER BY seq", (org_id,)))
    return records


def verify(path: Path | None = None, *, org_id: int = STAFF_ORG) -> tuple[bool, int, str]:
    """Return (ok, records_checked, message)."""
    prev = GENESIS
    n = 0
    for n, rec in enumerate(_legacy(path) if path is not None else _records(org_id), 1):
        h = rec.pop("hash")
        if path is None and rec.get("org_id", STAFF_ORG) != org_id:
            return False, n, f"line {n}: organization mismatch"
        if rec["prev"] != prev:
            return False, n, f"line {n}: chain broken (prev mismatch)"
        if _hash(rec) != h:
            return False, n, f"line {n}: record was modified"
        prev = h
    return True, n, "chain intact" if n else "no audit log yet"


def tail(n: int | None = 20, *, org_id: int = STAFF_ORG) -> list[dict]:
    records = _records(org_id)
    if any(record.get("org_id", STAFF_ORG) != org_id for record in records):
        raise ValueError("Audit record belongs to a different organization")
    return records if n is None else records[-n:]
