"""RBAC + command classification.

Every shell command is sorted into one of three risk classes:
  read    — on the allowlist, no shell metacharacters → runs without approval
  change  — anything else not denied → needs a human approval token
  denied  — matches the denylist → never runs, whatever the role

Roles (config/policy.yaml) cap the highest risk a user may even request."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from enum import IntEnum

from .settings import load_yaml


class Risk(IntEnum):
    READ = 0
    CHANGE = 1
    DESTRUCTIVE = 2
    DENIED = 9


@dataclass
class Verdict:
    risk: Risk
    reason: str

    @property
    def needs_approval(self) -> bool:
        return Risk.CHANGE <= self.risk < Risk.DENIED

    @property
    def allowed(self) -> bool:
        return self.risk != Risk.DENIED


# Characters that let one "read" command smuggle in another.
_META = re.compile(r"[;&|`$<>\\\n]|\(\s*\)")


def _policy() -> dict:
    return load_yaml("policy.yaml")


def classify_command(command: str) -> Verdict:
    cmd = command.strip()
    if not cmd:
        return Verdict(Risk.DENIED, "empty command")
    pol = _policy()
    for pat in pol.get("deny_patterns", []):
        if re.search(pat, cmd):
            return Verdict(Risk.DENIED, f"matches deny pattern: {pat}")
    for pat in pol.get("destructive_patterns", []):
        if re.search(pat, cmd):
            return Verdict(Risk.DESTRUCTIVE, f"destructive: {pat}")
    if _META.search(cmd):
        return Verdict(Risk.CHANGE, "shell metacharacters — treated as a change")
    try:
        argv = shlex.split(cmd)
    except ValueError as e:
        return Verdict(Risk.CHANGE, f"unparseable: {e}")
    for allowed in pol.get("read_allowlist", []):
        want = shlex.split(allowed)
        if argv[: len(want)] == want:
            # Block write flags on otherwise read-only tools.
            bad = set(pol.get("read_forbidden_flags", {}).get(want[0], []))
            if any(a == f or a.startswith(f + "=") for a in argv for f in bad):
                return Verdict(Risk.CHANGE, f"{want[0]} with write flag")
            return Verdict(Risk.READ, f"allowlisted: {allowed}")
    return Verdict(Risk.CHANGE, "not on read allowlist")


def role_max_risk(role: str) -> Risk:
    roles = _policy().get("roles", {})
    name = roles.get(role, {}).get("max_risk", "read")
    return Risk[name.upper()]


def check_role(role: str, risk: Risk) -> Verdict | None:
    """Return a denial Verdict if `role` may not request `risk`, else None."""
    if role not in _policy().get("roles", {}):
        return Verdict(Risk.DENIED, f"unknown role '{role}'")
    if risk > role_max_risk(role):
        return Verdict(Risk.DENIED, f"role '{role}' may not run {risk.name.lower()} actions")
    return None


def url_allowed(url: str) -> Verdict:
    from urllib.parse import urlparse

    pol = _policy().get("browser", {})
    u = urlparse(url)
    if u.scheme not in ("http", "https"):
        return Verdict(Risk.DENIED, f"scheme '{u.scheme}' not allowed")
    host = (u.hostname or "").lower()
    for blocked in pol.get("blocked_domains", []):
        if host == blocked or host.endswith("." + blocked):
            return Verdict(Risk.DENIED, f"blocked domain {blocked}")
    allow = pol.get("allowed_domains", [])
    if allow and not any(host == d or host.endswith("." + d) for d in allow):
        return Verdict(Risk.DENIED, f"{host} not in browser allowed_domains")
    return Verdict(Risk.READ, "ok")
