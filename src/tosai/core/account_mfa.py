"""TOTP and one-time recovery codes for an already authenticated account."""
import base64
import hashlib
import hmac
import os
import re
import secrets
import struct

from cryptography.fernet import Fernet, InvalidToken


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS account_totp (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        org_id INTEGER NOT NULL REFERENCES orgs(id), ciphertext BLOB NOT NULL,
        pending_until REAL, last_step INTEGER NOT NULL DEFAULT -1)""")
    con.execute("""CREATE TABLE IF NOT EXISTS account_totp_recovery (
        user_id INTEGER NOT NULL REFERENCES account_totp(user_id) ON DELETE CASCADE,
        hash TEXT NOT NULL, PRIMARY KEY(user_id, hash))""")


def cipher():
    try:
        return Fernet(os.environ["TOSAI_AUTH_MASTER_KEY"].encode("ascii"))
    except (KeyError, ValueError):
        raise ValueError("Account MFA key is unavailable.") from None


def active(con, user_id, org_id):
    setup(con)
    return bool(con.execute("""SELECT 1 FROM account_totp JOIN users ON users.id=account_totp.user_id
                            WHERE user_id=? AND users.org_id=? AND pending_until IS NULL""",
                            (user_id, org_id)).fetchone())


def start(con, user_id, org_id, now):
    setup(con)
    if active(con, user_id, org_id):
        raise ValueError("MFA is already enabled.")
    seed = secrets.token_bytes(20)
    con.execute("""INSERT OR REPLACE INTO account_totp(user_id, org_id, ciphertext, pending_until)
                   VALUES (?, ?, ?, ?)""", (user_id, org_id, cipher().encrypt(seed), now + 600))
    return base64.b32encode(seed).decode("ascii")


def otp(seed, step):
    mac = hmac.digest(seed, struct.pack(">Q", step), "sha1")
    offset = mac[-1] & 15
    value = int.from_bytes(mac[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1000000:06d}"


def _match(ciphertext, code, now, last_step):
    if not code or not re.fullmatch(r"[0-9]{6}", code):
        return None
    try:
        seed = cipher().decrypt(ciphertext)
    except (InvalidToken, ValueError):
        return None
    step = int(now // 30)
    return next((candidate for candidate in (step, step - 1, step + 1)
                 if candidate > last_step and candidate >= 0
                 and hmac.compare_digest(code, otp(seed, candidate))), None)


def authorize(con, user_id, org_id, code, now, *, required=False):
    setup(con)
    row = con.execute("""SELECT ciphertext,last_step FROM account_totp JOIN users ON users.id=account_totp.user_id
                         WHERE user_id=? AND users.org_id=? AND pending_until IS NULL""", (user_id, org_id)).fetchone()
    if not row:
        return not required
    if code and re.fullmatch(r"[a-zA-Z0-9_-]{22}", code):
        removed = con.execute("DELETE FROM account_totp_recovery WHERE user_id=? AND hash=?",
                              (user_id, hashlib.sha256(code.encode()).hexdigest())).rowcount
        return bool(removed)
    step = _match(row[0], code, now, row[1])
    if step is None:
        return False
    con.execute("UPDATE account_totp SET last_step=? WHERE user_id=?", (step, user_id))
    return True


def confirm(con, user_id, org_id, code, now):
    row = con.execute("""SELECT ciphertext FROM account_totp
                         WHERE user_id=? AND org_id=? AND pending_until>?""", (user_id, org_id, now)).fetchone()
    step = _match(row[0], code, now, -1) if row else None
    if step is None:
        raise ValueError("Verification code is invalid or enrollment has expired.")
    con.execute("UPDATE account_totp SET pending_until=NULL,last_step=? WHERE user_id=? AND org_id=?",
                (step, user_id, org_id))
    recovery = [secrets.token_urlsafe(16) for _ in range(8)]
    con.executemany("INSERT INTO account_totp_recovery VALUES (?, ?)",
                    [(user_id, hashlib.sha256(code.encode()).hexdigest()) for code in recovery])
    return recovery
