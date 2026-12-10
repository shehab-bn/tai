"""Users, passwords and login sessions (SQLite at data/tosai.db).

Passwords: scrypt (stdlib) with a per-user salt. Sessions: random 256-bit
ids; only their SHA-256 is stored, so a leaked DB can't be replayed as
cookies. Failed logins lock the account for 15 min after 5 tries."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass

from .plans import check_users
from . import org_control
from .tenancy import STAFF_ORG, connect

ROLES = ("viewer", "operator", "admin")
SESSION_TTL = 12 * 3600
SESSION_IDLE_TTL = 3600
DEVICE_PREFIX = "td1."
_TOKEN_BYTES = 32
_TOKEN_LENGTH = (_TOKEN_BYTES * 8 + 5) // 6
MAX_FAILS = 5
LOCK_SECONDS = 15 * 60
MIN_PASSWORD = 10
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_N, _R, _P = 2**14, 8, 1


@dataclass
class User:
    id: int
    email: str
    name: str
    role: str
    org_id: int = STAFF_ORG
    platform_admin: bool = False


def _db() -> sqlite3.Connection:
    con = connect()
    con.row_factory = sqlite3.Row
    return con


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${dk.hex()}"


def _check_password(pw: str, stored: str) -> bool:
    _, n, r, p, salt, dk = stored.split("$")
    got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    return hmac.compare_digest(got.hex(), dk)


# A real hash to compare against when the email doesn't exist, so a wrong
# email takes as long as a wrong password (no user enumeration by timing).
_DUMMY = hash_password(secrets.token_hex(8))


def validate_password(pw: str) -> None:
    if len(pw) < MIN_PASSWORD:
        raise ValueError(f"password must be at least {MIN_PASSWORD} characters")


def add_user(email: str, name: str, role: str, password: str, *, org_id: int = STAFF_ORG,
             platform_admin: bool = False) -> User:
    if not _EMAIL.match(email):
        raise ValueError("not a valid email")
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    validate_password(password)
    if platform_admin and org_id != STAFF_ORG:
        raise ValueError("Platform admins must belong to Toshost staff")
    hashed = hash_password(password)
    with closing(_db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        check_users(con, org_id)
        cur = con.execute("INSERT INTO users(email,name,role,pw,created,org_id,platform_admin) VALUES (?,?,?,?,?,?,?)",
                          (email.strip().lower(), name.strip() or email.split("@")[0], role, hashed, time.time(), org_id, platform_admin))
        return User(cur.lastrowid, email.lower(), name, role, org_id, platform_admin)


def set_password(email: str, password: str, *, org_id: int = STAFF_ORG, allow_platform: bool = True) -> None:
    validate_password(password)
    with closing(_db()) as con, con:
        uid = con.execute(
            "SELECT id FROM users WHERE email=? AND org_id=? AND (platform_admin=0 OR ?)",
            (email, org_id, allow_platform),
        ).fetchone()
        if not uid:
            raise KeyError(email)
        con.execute("UPDATE users SET pw=?, fails=0, locked_until=0 WHERE id=? AND org_id=?",
                    (hash_password(password), uid[0], org_id))
        con.execute("DELETE FROM sessions WHERE user_id=? AND org_id=?", (uid[0], org_id))  # sign out everywhere


class LastActiveAdmin(ValueError):
    pass


def _account_for_update(con: sqlite3.Connection, email: str, removes_admin: bool,
                        org_id: int, allow_platform: bool) -> sqlite3.Row:
    # Serialize the check and mutation across API threads and CLI processes.
    con.execute("BEGIN IMMEDIATE")
    row = con.execute(
        "SELECT id, role, disabled FROM users WHERE email=? AND org_id=? AND (platform_admin=0 OR ?)",
        (email, org_id, allow_platform),
    ).fetchone()
    if row is None:
        raise KeyError(email)
    if removes_admin and row["role"] == "admin" and not row["disabled"]:
        other = con.execute(
            "SELECT 1 FROM users WHERE org_id=? AND role='admin' AND disabled=0 AND id<>? LIMIT 1",
            (org_id, row["id"]),
        ).fetchone()
        if other is None:
            raise LastActiveAdmin("At least one enabled admin is required")
    return row


def set_role(email: str, role: str, *, org_id: int = STAFF_ORG, allow_platform: bool = True) -> None:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    with closing(_db()) as con, con:
        row = _account_for_update(con, email, removes_admin=role != "admin", org_id=org_id, allow_platform=allow_platform)
        con.execute("UPDATE users SET role=? WHERE id=? AND org_id=?", (role, row["id"], org_id))


def set_disabled(email: str, disabled: bool, *, org_id: int = STAFF_ORG, allow_platform: bool = True) -> None:
    with closing(_db()) as con, con:
        row = _account_for_update(con, email, removes_admin=disabled, org_id=org_id, allow_platform=allow_platform)
        con.execute("UPDATE users SET disabled=? WHERE id=? AND org_id=?", (int(disabled), row["id"], org_id))
        if disabled:
            con.execute("DELETE FROM sessions WHERE user_id=? AND org_id=?", (row["id"], org_id))


def set_platform_admin(email: str, enabled: bool) -> bool:
    """Change the staff-only privilege and invalidate existing sessions."""
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT id, platform_admin FROM users WHERE email=? AND org_id=?",
            (email.strip().lower(), STAFF_ORG),
        ).fetchone()
        if row is None:
            raise ValueError("No such staff account")
        previous = bool(row["platform_admin"])
        if previous != enabled:
            con.execute("UPDATE users SET platform_admin=? WHERE id=?", (enabled, row["id"]))
            con.execute("DELETE FROM sessions WHERE user_id=? AND org_id=?", (row["id"], STAFF_ORG))
        return previous


def list_users(org_id: int = STAFF_ORG) -> list[dict]:
    with closing(_db()) as con:
        return [dict(r) for r in con.execute(
            "SELECT id,email,name,role,disabled,fails,locked_until FROM users WHERE org_id=? ORDER BY id", (org_id,))]


def has_users() -> bool:
    with closing(_db()) as con:
        return con.execute("SELECT 1 FROM users WHERE disabled=0 LIMIT 1").fetchone() is not None


class LoginError(Exception):
    pass


def _requires_mfa(org, role, platform):
    return (os.getenv("TOSAI_REQUIRE_PRIVILEGED_MFA") == "1"
            and (org == STAFF_ORG or role == "admin" or platform))


def _failed_login(con, row, now):
    fails = row["fails"] + 1
    lock = now + LOCK_SECONDS if fails >= MAX_FAILS else 0
    con.execute("UPDATE users SET fails=?, locked_until=? WHERE id=? AND org_id=?",
                (0 if lock else fails, lock, row["id"], row["org_id"]))
    return "Wrong email or password."


def login(email: str, password: str, *, device: bool = False, otp: str | None = None) -> tuple[str, User]:
    """Return (session_id, user) or raise LoginError with a generic message."""
    from . import account_mfa

    now = time.time()
    error = None
    with closing(_db()) as con:
        # Commit before raising: an exception inside `with con` would roll
        # back the failed-attempt counter and the lockout would never trigger.
        with con:
            # Serialize issuance with password resets and account disabling.
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT * FROM users WHERE lower(trim(email))=?", (email.strip().lower(),)).fetchone()
            org_id = row["org_id"] if row is not None else None
            if row is None:
                _check_password(password, _DUMMY)
                error = "Wrong email or password."
            elif row["locked_until"] > now:
                error = "Too many failed attempts. Try again in a few minutes."
            elif not _check_password(password, row["pw"]) or row["disabled"]:
                error = _failed_login(con, row, now)
            elif org_control.suspended(con, org_id):
                error = "Wrong email or password."
            elif device and (org_id == STAFF_ORG or row["platform_admin"]):
                error = "Wrong email or password."
            elif not account_mfa.authorize(
                con, row["id"], org_id, otp, now,
                required=_requires_mfa(org_id, row["role"], row["platform_admin"]),
            ):
                error = _failed_login(con, row, now)
            else:
                con.execute("UPDATE users SET fails=0 WHERE id=? AND org_id=?", (row["id"], org_id))
                sid = (DEVICE_PREFIX if device else "") + secrets.token_urlsafe(_TOKEN_BYTES)
                con.execute("DELETE FROM sessions WHERE org_id=? AND (expires<=? OR last_active<=?)",
                            (org_id, now, now - SESSION_IDLE_TTL))
                con.execute("INSERT INTO sessions (sid_hash,user_id,created,expires,org_id,last_active) VALUES (?,?,?,?,?,?)",
                            (_h(sid), row["id"], now, now + SESSION_TTL, org_id, now))
    if error:
        raise LoginError(error)
    return sid, User(row["id"], row["email"], row["name"], row["role"], org_id, bool(row["platform_admin"]))


def is_device_token(sid: str) -> bool:
    # Keep all existing 43-character browser sessions valid.
    return len(sid) == len(DEVICE_PREFIX) + _TOKEN_LENGTH and sid.startswith(DEVICE_PREFIX)


def session_user(sid: str | None, *, device: bool = False, touch: bool = True) -> User | None:
    if not sid or is_device_token(sid) != device:
        return None
    with closing(_db()) as con, con:
        return session_user_in(con, sid, device=device, touch=touch)


def session_user_in(con, sid: str | None, *, device: bool = False, touch: bool = False) -> User | None:
    """Resolve a session using the caller's transaction."""
    if not sid or is_device_token(sid) != device:
        return None
    now = time.time()
    params = (_h(sid), now, now - SESSION_IDLE_TTL)
    if touch:
        con.execute(
            "UPDATE sessions SET last_active=max(last_active, ?) "
            "WHERE sid_hash=? AND expires>? AND last_active>? AND EXISTS "
            "(SELECT 1 FROM users WHERE id=sessions.user_id AND org_id=sessions.org_id AND disabled=0)",
            (now, *params),
        )
    row = con.execute(
        "SELECT u.id,u.email,u.name,u.role,u.org_id,u.platform_admin FROM sessions s "
        "JOIN users u ON u.id=s.user_id AND u.org_id=s.org_id "
        "WHERE s.sid_hash=? AND s.expires>? AND s.last_active>? AND u.disabled=0", params).fetchone()
    if not row or org_control.suspended(con, row[4]):
        return None
    if _requires_mfa(row[4], row[3], row[5]):
        from . import account_mfa

        if not account_mfa.active(con, row[0], row[4]):
            return None
    return User(*row[:5], bool(row[5]))


def logout(sid: str | None) -> None:
    if sid:
        with closing(_db()) as con, con:
            con.execute("DELETE FROM sessions WHERE sid_hash=?", (_h(sid),))


def _h(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()
