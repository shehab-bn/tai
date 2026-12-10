"""Storage for explicitly approved public FAQ answers."""

import hashlib
import hmac
import json
import sqlite3
import time

from cryptography.fernet import Fernet

MAX_TTL = 7 * 24 * 60 * 60


def initialize(con: sqlite3.Connection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS brain_answers (
            org_id INTEGER NOT NULL,
            lookup_key TEXT NOT NULL,
            answer BLOB NOT NULL,
            expires_at INTEGER NOT NULL,
            PRIMARY KEY (org_id, lookup_key)
        )
    """)


def _lookup_key(key: bytes, org_id: int, route: str, question: str) -> str:
    message = json.dumps(["brain-faq-v1", org_id, route, question]).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def save_approved(
    con: sqlite3.Connection, org_id: int, cipher: Fernet, index_key: bytes,
    *, route: str, question: str, answer: str, ttl: int, now: int | None = None,
) -> None:
    if not route or not question or not answer:
        raise ValueError("Route, question, and answer are required.")
    if len(question.encode()) > 4096 or len(answer.encode()) > 32768:
        raise ValueError("FAQ entry is too large.")
    if not 1 <= ttl <= MAX_TTL:
        raise ValueError("FAQ expiry is outside the permitted range.")
    timestamp = int(time.time()) if now is None else now
    # Reclaim expired entries for this tenant as public FAQs are added.
    con.execute("DELETE FROM brain_answers WHERE org_id = ? AND expires_at <= ?", (org_id, timestamp))
    lookup_key = _lookup_key(index_key, org_id, route, question)
    count = con.execute("SELECT count(*) FROM brain_answers WHERE org_id=? AND lookup_key != ?",
                        (org_id, lookup_key)).fetchone()[0]
    if count >= 256:
        raise ValueError("Organization FAQ cache is full.")
    con.execute(
        """INSERT INTO brain_answers VALUES (?, ?, ?, ?)
        ON CONFLICT (org_id, lookup_key) DO UPDATE
        SET answer = excluded.answer, expires_at = excluded.expires_at""",
        (org_id, lookup_key,
         cipher.encrypt(answer.encode()), timestamp + ttl),
    )


def lookup(
    con: sqlite3.Connection, org_id: int, cipher: Fernet, index_key: bytes,
    *, route: str, question: str, enabled: bool, public_context: bool,
    now: int | None = None,
) -> str | None:
    if not enabled or not public_context or len(question.encode()) > 4096:
        return None
    row = con.execute(
        "SELECT answer FROM brain_answers WHERE org_id = ? AND lookup_key = ? AND expires_at > ?",
        (org_id, _lookup_key(index_key, org_id, route, question), int(time.time()) if now is None else now),
    ).fetchone()
    return cipher.decrypt(row[0]).decode() if row else None


def purge(con: sqlite3.Connection, org_id: int) -> int:
    return con.execute("DELETE FROM brain_answers WHERE org_id = ?", (org_id,)).rowcount
