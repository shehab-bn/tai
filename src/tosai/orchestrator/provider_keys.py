"""Explicit opt-in to an encrypted key pool for an existing model provider."""
import itertools
import json
import time
import sqlite3
from threading import Lock
from uuid import uuid4

from cryptography.fernet import InvalidToken

from tosai.core import audit, plans
from . import model_catalog as catalog

_rotation = itertools.count()
_rotation_lock = Lock()


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ai_key_pools (
        provider TEXT PRIMARY KEY REFERENCES ai_providers(name) ON DELETE CASCADE
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS ai_provider_keys (
        id TEXT PRIMARY KEY,
        provider TEXT NOT NULL REFERENCES ai_key_pools(provider) ON DELETE CASCADE,
        label TEXT NOT NULL, enabled INTEGER NOT NULL, created REAL NOT NULL,
        ciphertext BLOB NOT NULL, hint TEXT, UNIQUE(provider, label)
    )""")


def list_keys(con, provider):
    setup(con)
    rows = con.execute("""
        SELECT id, label, enabled, created, hint FROM ai_provider_keys
        WHERE provider=? ORDER BY created, id
    """, (provider,))
    keys = [{"id": key_id, "label": label, "enabled": bool(enabled), "created": created, "hint": hint,
             "requests": 0, "cost": 0, "last_used": None, "last_error": None}
            for key_id, label, enabled, created, hint in rows]
    counts = {}
    if plans.usage_exists(con):
        counts = {key_id: (count, cost, recent, error) for key_id, count, cost, recent, error in con.execute("""
            SELECT json_extract(value, '$.credential_id'), count(*),
                sum(COALESCE(json_extract(value, '$.cost'), 0)), max(created),
                max(CASE WHEN json_extract(value, '$.outcome') != 'ok' THEN created END)
            FROM ai_usage, json_each(attempts)
            WHERE created >= ? AND json_extract(value, '$.provider')=?
            GROUP BY 1
        """, (plans.month_start(time.time()), provider))}
    for item in keys:
        if item["id"] in counts:
            item["requests"], item["cost"], item["last_used"], item["last_error"] = counts[item["id"]]
    return keys


def change(provider, who, *, key_id=None, label=None, secret=None, enabled=True, delete=False):
    with catalog._db() as con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        found = con.execute("SELECT config FROM ai_providers WHERE name=?", (provider,)).fetchone()
        if found is None:
            raise KeyError(provider)
        if json.loads(found[0])["kind"] in {"ollama", "vllm"}:
            raise ValueError("Local model providers do not use a credential pool.")
        existing = None
        if key_id:
            existing = con.execute("SELECT label, ciphertext, hint FROM ai_provider_keys WHERE provider=? AND id=?",
                                   (provider, key_id)).fetchone()
            if existing is None:
                raise KeyError(key_id)
        if delete:
            con.execute("DELETE FROM ai_provider_keys WHERE provider=? AND id=?", (provider, key_id))
            event = "provider_key_deleted"
            label = existing[0]
        else:
            if not existing:
                count = con.execute("SELECT count(*) FROM ai_provider_keys WHERE provider=?", (provider,)).fetchone()[0]
                if not secret or count >= 12:
                    raise ValueError("A key is required and a provider can hold up to 12 keys.")
                key_id = uuid4().hex
            con.execute("INSERT OR IGNORE INTO ai_key_pools VALUES (?)", (provider,))
            ciphertext, hint = existing[1:] if existing else (None, None)
            if secret:
                if existing:
                    con.execute("DELETE FROM ai_provider_keys WHERE provider=? AND id=?", (provider, key_id))
                    key_id = uuid4().hex
                ciphertext = catalog._cipher().encrypt(secret.encode())
                hint = secret[-4:] if len(secret) > 4 else None
            try:
                con.execute("""INSERT INTO ai_provider_keys VALUES (?, ?, ?, ?, ?, ?, ?)
                               ON CONFLICT(id) DO UPDATE SET label=excluded.label, enabled=excluded.enabled,
                                 ciphertext=excluded.ciphertext, hint=excluded.hint""",
                            (key_id, provider, label, int(enabled), time.time(), ciphertext, hint))
            except sqlite3.IntegrityError:
                raise ValueError("Credential labels must be unique per provider.") from None
            event = "provider_key_saved"
        audit.record_in(con, event, who.email, org_id=who.org_id, provider=provider,
                        credential_label=label, enabled=enabled and not delete, replaced=secret is not None)
        return list_keys(con, provider)


def entries(con, step, config, legacy, *, selected=None):
    setup(con)
    if not con.execute("SELECT 1 FROM ai_key_pools WHERE provider=?", (step.provider,)).fetchone():
        return [catalog._entry(step, config, legacy)] if selected is None else []
    rows = con.execute("""
        SELECT id, label, ciphertext FROM ai_provider_keys WHERE provider=? AND enabled=1
        ORDER BY created, id
    """, (step.provider,)).fetchall()
    if selected is not None:
        rows = [row for row in rows if row[0] == selected]
    if len(rows) > 1:
        with _rotation_lock:
            start = next(_rotation) % len(rows)
        rows = rows[start:] + rows[:start]
    result = []
    for key_id, label, ciphertext in rows:
        try:
            entry = catalog._entry(step, config, ciphertext)
        except (catalog.KeyUnavailable, InvalidToken):
            continue
        result.append({**entry, "credential_id": key_id, "credential_label": label})
    return result


def still_enabled(entry):
    """Recheck a route candidate immediately before it can dispatch a provider call."""
    if not entry.get("from_catalog"):
        return True
    provider = entry["provider_name"]
    with catalog._db() as con:
        setup(con)
        row = con.execute("SELECT config,ciphertext FROM ai_providers WHERE name=?", (provider,)).fetchone()
        if row is None:
            return False
        config = json.loads(row[0])
        base = config["base_url"] or catalog.OFFICIAL_ENDPOINTS.get(config["kind"])
        if not config["enabled"] or base != entry["api_base"]:
            return False
        if key_id := entry.get("credential_id"):
            return bool(con.execute("""SELECT 1 FROM ai_provider_keys
                                      WHERE provider=? AND id=? AND enabled=1""", (provider, key_id)).fetchone())
        if con.execute("SELECT 1 FROM ai_key_pools WHERE provider=?", (provider,)).fetchone():
            return False
        try:
            return (catalog._cipher().decrypt(row[1]).decode() == entry["api_key"]
                    if row[1] else entry["api_key"] == "local-no-key")
        except (catalog.KeyUnavailable, InvalidToken):
            return False
