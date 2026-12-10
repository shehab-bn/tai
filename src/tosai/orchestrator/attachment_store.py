"""Encrypted attachment storage and transactional quotas."""
import hashlib
import hmac
import json
import os
import time
from contextlib import closing, contextmanager
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from tosai.core import audit, plans
from tosai.core.tenancy import connect


def cipher():
    try:
        return Fernet(os.environ["TOSAI_ATTACHMENT_MASTER_KEY"].encode("ascii"))
    except (KeyError, ValueError):
        raise HTTPException(503, "Attachments are unavailable. Ask your TosAI administrator to configure a valid TOSAI_ATTACHMENT_MASTER_KEY.") from None


def _setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS chat_attachments (
        id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
        chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        user TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL,
        sha256 TEXT NOT NULL, kind TEXT NOT NULL, created REAL NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS generated_attachments (
        attachment_id TEXT PRIMARY KEY REFERENCES chat_attachments(id) ON DELETE CASCADE
    )""")
    con.execute("""CREATE INDEX IF NOT EXISTS attachment_scope
                   ON chat_attachments(org_id, chat_id, user)""")
    con.execute("""CREATE TABLE IF NOT EXISTS chat_attachment_blobs (
        id TEXT PRIMARY KEY REFERENCES chat_attachments(id) ON DELETE CASCADE,
        content BLOB NOT NULL, extracted BLOB, extracted_size INTEGER NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS attachment_attempts (
        org_id INTEGER NOT NULL REFERENCES orgs(id), created REAL NOT NULL, count INTEGER NOT NULL
    )""")
    con.execute("""CREATE INDEX IF NOT EXISTS attachment_attempt_time
                   ON attachment_attempts(org_id, created)""")

    con.execute("""CREATE TABLE IF NOT EXISTS attachment_receipts (
        org_id INTEGER NOT NULL REFERENCES orgs(id),
        chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        user TEXT NOT NULL, receipt_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
        ids TEXT NOT NULL, PRIMARY KEY(org_id, chat_id, user, receipt_key)
    )""")


@contextmanager
def owned(who, sid, *, write=False):
    scope = (who.org_id, sid, who.email)
    with closing(connect()) as con, con:
        if write:
            con.execute("BEGIN IMMEDIATE")
        if not con.execute("SELECT 1 FROM api_chats WHERE org_id=? AND id=? AND user=?", scope).fetchone():
            raise HTTPException(404, "No such chat.")
        _setup(con)
        yield con, scope


def limits(con, org_id):
    return plans.assigned(con, org_id) or plans.DEFAULT_ATTACHMENT_LIMITS


def admit(who, sid, count):
    with owned(who, sid, write=True) as (con, scope):
        plan = limits(con, who.org_id)
        now = time.time()
        con.execute("DELETE FROM attachment_attempts WHERE org_id=? AND created <= ?",
                    (who.org_id, now - 3600))
        used, = con.execute("SELECT COALESCE(SUM(count), 0) FROM attachment_attempts WHERE org_id=?",
                            scope[:1]).fetchone()
        if used + count > plan.attachment_uploads_per_hour:
            raise HTTPException(429, "Your organization has reached its hourly upload limit.")
        con.execute("INSERT INTO attachment_attempts VALUES (?, ?, ?)", (who.org_id, now, count))


def _receipt(con, scope, receipt_key, fingerprint):
    if receipt_key is None:
        return None
    row = con.execute("""SELECT fingerprint, ids FROM attachment_receipts
        WHERE org_id=? AND chat_id=? AND user=? AND receipt_key=?""", (*scope, receipt_key)).fetchone()
    if row is None:
        return None
    if not hmac.compare_digest(row[0], fingerprint):
        raise HTTPException(409, "This upload retry key belongs to different files.")
    items = []
    fields = ("id", "name", "mime", "size", "sha256", "kind", "created")
    for aid in json.loads(row[1]):
        item = con.execute("""SELECT id, name, mime, size, sha256, kind, created
            FROM chat_attachments WHERE org_id=? AND chat_id=? AND user=? AND id=?""",
            (*scope, aid)).fetchone()
        items.append(dict(zip(fields, item)) if item else {"id": aid, "unavailable": True})
    return items


def replay(who, sid, receipt_key, fingerprint, authorize):
    if receipt_key is not None:
        with owned(who, sid, write=True) as (con, scope):
            authorize(con)
            return _receipt(con, scope, receipt_key, fingerprint)
    return None


def save(who, sid, attachments, *, receipt_key=None, fingerprint=None, authorize=None, generated=False, on_save=None):
    key = cipher()
    rows = []
    for name, mime, kind, content, text in attachments:
        item = dict(id=uuid4().hex, name=name, mime=mime, size=len(content),
                    sha256=hashlib.sha256(content).hexdigest(), kind=kind, created=time.time())
        extracted = text.encode() if kind == "pdf" else b""
        rows.append((item, key.encrypt(content), key.encrypt(extracted) if extracted else None, len(extracted)))
    with owned(who, sid, write=True) as (con, scope):
        plan = limits(con, who.org_id)
        if authorize is not None:
            authorize(con)
        prior = _receipt(con, scope, receipt_key, fingerprint)
        if prior is not None:
            return prior
        if len(rows) > plan.attachment_files_per_message:
            raise HTTPException(413, "Too many files for one message.")
        size = sum(item["size"] + extracted_size for item, _, _, extracted_size in rows)
        for item, _, _, _ in rows:
            cap = plan.attachment_text_bytes if item["kind"] == "text" else plan.attachment_file_bytes
            if item["size"] > cap:
                raise HTTPException(413, "Attachment exceeds your plan's file limit.")
        org_bytes, chat_bytes = con.execute(
            """SELECT COALESCE(SUM(size + extracted_size), 0),
                      COALESCE(SUM(CASE WHEN chat_id=? AND user=? THEN size + extracted_size END), 0)
               FROM chat_attachments JOIN chat_attachment_blobs USING(id) WHERE org_id=?""", (sid, who.email, who.org_id)
        ).fetchone()
        if org_bytes + size > plan.attachment_org_bytes or chat_bytes + size > plan.attachment_chat_bytes:
            raise HTTPException(413, "Attachment storage limit reached.")
        for item, payload, extracted, extracted_size in rows:
            con.execute("""INSERT INTO chat_attachments
                (org_id, chat_id, user, id, name, mime, size, sha256, kind, created)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (*scope, *item.values()))
            con.execute("INSERT INTO chat_attachment_blobs VALUES (?, ?, ?, ?)",
                        (item["id"], payload, extracted, extracted_size))
        items = [item for item, _, _, _ in rows]
        if generated:
            from . import state

            for item in items:
                con.execute("INSERT INTO generated_attachments VALUES (?)", (item["id"],))
                item["generated"] = True
            state._append(con, sid, {"type": "image_generated", "attachment_ids": [item["id"] for item in items]},
                          who.org_id)
        if receipt_key is not None:
            con.execute("INSERT INTO attachment_receipts VALUES (?, ?, ?, ?, ?, ?)",
                        (*scope, receipt_key, fingerprint, json.dumps([item["id"] for item in items])))
        if on_save is not None:
            on_save(con, items)
        kinds = {item["kind"] for item in items}
        audit.record_in(con, "attachment_upload", who.email, org_id=who.org_id,
                        chat=sid, kind=next(iter(kinds)) if len(kinds) == 1 else "mixed",
                        size=sum(item["size"] for item in items), result="accepted")
    return items


def get(con, scope, aid, *, download=False):
    fields = "name, mime, content" if download else "kind, size"
    join = "JOIN chat_attachment_blobs USING(id)" if download else ""
    row = con.execute(f"""SELECT {fields} FROM chat_attachments {join}
        WHERE org_id=? AND chat_id=? AND user=? AND id=?""", (*scope, aid)).fetchone()
    if row is None:
        raise HTTPException(404, "No such attachment.")
    if not download:
        return row
    name, mime, content = row
    try:
        return name, mime, cipher().decrypt(content)
    except InvalidToken:
        raise HTTPException(503, "Attachment could not be decrypted.") from None
