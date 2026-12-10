"""Bound local SSH admission and persist rolling per-organization quotas."""
import time
from collections import Counter
from contextlib import closing, contextmanager
from threading import Lock

from tosai.core.tenancy import connect

_active = Counter()
_lock = Lock()


class LimitReached(ValueError):
    pass


@contextmanager
def reserve(org_id: int, kind: str, concurrency: int, hourly: int):
    scope = (kind, org_id)
    with _lock:
        if _active[scope] >= concurrency or sum(_active.values()) >= 8:
            raise LimitReached("Too many concurrent SSH requests.")
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("""CREATE TABLE IF NOT EXISTS client_ssh_requests (
                kind TEXT NOT NULL, org_id INTEGER NOT NULL, created REAL NOT NULL)""")
            con.execute("""CREATE INDEX IF NOT EXISTS client_ssh_request_time
                ON client_ssh_requests(kind, org_id, created)""")
            now = time.time()
            con.execute("DELETE FROM client_ssh_requests WHERE created <= ?", (now - 3600,))
            count = con.execute(
                "SELECT COUNT(*) FROM client_ssh_requests WHERE kind=? AND org_id=?", scope,
            ).fetchone()[0]
            if count >= hourly:
                raise LimitReached("Hourly SSH request limit reached.")
            con.execute("INSERT INTO client_ssh_requests VALUES (?, ?, ?)", (*scope, now))
        _active[scope] += 1
    try:
        yield
    finally:
        with _lock:
            _active[scope] -= 1
            if not _active[scope]:
                del _active[scope]
