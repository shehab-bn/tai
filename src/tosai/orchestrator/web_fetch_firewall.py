"""Render the independent nftables policy for a dedicated IPv4 fetch host."""
from ipaddress import IPv4Address, IPv4Network, ip_address, ip_network
import os

SPECIAL = (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
    "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24",
    "203.0.113.0/24", "224.0.0.0/3",
)


def rules(blocked_cidrs: str, resolver: str) -> str:
    if not blocked_cidrs:
        raise ValueError("Toshost network ranges are required.")
    networks = [ip_network(value.strip()) for value in blocked_cidrs.split(",")]
    denied = [IPv4Network(value) for value in SPECIAL]
    operator_ranges = [net for net in networks if net.version == 4]
    if not operator_ranges:
        raise ValueError("Toshost IPv4 network ranges are required.")
    denied.extend(operator_ranges)
    dns = ip_address(resolver)
    if not isinstance(dns, IPv4Address) or not dns.is_global or any(dns in net for net in denied):
        raise ValueError("Use a public IPv4 DNS resolver outside the blocked ranges.")
    members = ", ".join(str(net) for net in denied)
    return f"""table inet tosai_fetch {{
    set denied4 {{ type ipv4_addr; flags interval; auto-merge; elements = {{ {members} }}; }}
    chain input {{
        type filter hook input priority filter; policy drop;
        ip saddr @denied4 drop
        meta nfproto ipv4 ct state established,related accept
    }}
    chain forward {{
        type filter hook forward priority filter; policy drop;
    }}
    chain output {{
        type filter hook output priority filter; policy drop;
        ip daddr @denied4 counter drop
        ip daddr {dns} udp dport 53 counter accept
        ip daddr {dns} tcp dport 53 counter accept
        meta nfproto ipv4 tcp dport 443 counter accept
    }}
}}
"""


if __name__ == "__main__":
    print(rules(os.environ["TOSAI_WEB_BLOCKED_CIDRS"], os.environ["TOSAI_WEB_DNS"]), end="")
