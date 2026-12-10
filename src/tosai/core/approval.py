"""Approval tokens — defense in depth for HITL.

The orchestrator mints a token only after a human approves a specific tool
call. MCP servers verify it themselves, so a server never runs a change just
because some client asked: the token is bound to (tool, exact arguments,
expiry) with an HMAC key the model never sees.

Key: env TOSAI_APPROVAL_KEY, else data/approval.key (created 0600 on first use)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from .settings import data_dir

TTL_SECONDS = 300


def _key() -> bytes:
    env = os.environ.get("TOSAI_APPROVAL_KEY")
    if env:
        return env.encode()
    p = data_dir() / "approval.key"
    if not p.exists():
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    return p.read_text().strip().encode()


def args_digest(tool: str, args: dict) -> str:
    from .risk import bare

    clean = {k: v for k, v in args.items() if k != "approval" and v is not None}
    blob = json.dumps([bare(tool), clean], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def mint(tool: str, args: dict, approver: str, role: str, ttl: int = TTL_SECONDS) -> str:
    # Independent decisions for the same action can occur within one second.
    body = {
        "t": _bare(tool), "d": args_digest(tool, args), "a": approver, "r": role,
        "e": int(time.time()) + ttl, "nonce": secrets.token_hex(16),
    }
    raw = json.dumps(body, separators=(",", ":")).encode()
    sig = hmac.new(_key(), raw, hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(raw).decode() + "." + sig


def verify(token: str | None, tool: str, args: dict) -> tuple[str, str]:
    """Return (approver, role), or raise PermissionError."""
    if not token:
        raise PermissionError("this action needs a human approval token")
    try:
        b64, sig = token.rsplit(".", 1)
        raw = base64.urlsafe_b64decode(b64.encode())
    except Exception as e:  # noqa: BLE001
        raise PermissionError("malformed approval token") from e
    good = hmac.new(_key(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, sig):
        raise PermissionError("approval token signature invalid")
    body = json.loads(raw)
    if body["e"] < time.time():
        raise PermissionError("approval token expired")
    if body["t"] != _bare(tool) or body["d"] != args_digest(tool, args):
        raise PermissionError("approval token was issued for a different action")
    _burn(sig, body["e"])
    return body["a"], body["r"]


def _burn(sig: str, expires: int) -> None:
    """Tokens are single-use: remember spent signatures until they expire."""
    import fcntl

    p = data_dir() / "spent_tokens.txt"
    now = time.time()
    with open(p, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.seek(0)
            live = [l.split() for l in f.read().splitlines() if l.strip()]
            live = [(s, int(e)) for s, e in live if int(e) >= now]
            if any(s == sig for s, _ in live):
                raise PermissionError("approval token already used")
            live.append((sig, expires))
            f.seek(0)
            f.truncate()
            f.write("".join(f"{s} {e}\n" for s, e in live))
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _bare(tool: str) -> str:
    from .risk import bare

    return bare(tool)
