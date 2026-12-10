"""Fail-closed destination checks shared by host-key discovery and execution."""
import os
from ipaddress import IPv4Address, IPv4Network


def ssh_enabled() -> bool:
    return os.environ.get("TOSAI_CLIENT_SSH_ENABLED") == "1"


def check_destination(host: str) -> None:
    if not ssh_enabled():
        raise PermissionError("Client SSH is disabled")
    try:
        blocked = [IPv4Network(item.strip()) for item in os.environ["TOSAI_CLIENT_SSH_BLOCKED_CIDRS"].split(",")]
        address = IPv4Address(host)
    except (KeyError, ValueError):
        raise PermissionError("Client SSH destination configuration is invalid") from None
    if not address.is_global or address.is_multicast or address.is_reserved or any(address in net for net in blocked):
        raise PermissionError("SSH destination is blocked")
