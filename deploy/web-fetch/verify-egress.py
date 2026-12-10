#!/usr/bin/env python3
"""Compare the dedicated fetch host's live policy with an offline reference."""
import argparse
import json
from ipaddress import collapse_addresses, ip_network
from pathlib import Path
import re
import shlex
import stat
import subprocess

from tosai.orchestrator.web_fetch_firewall import rules

TABLE = ("inet", "tosai_fetch")
CONFIG = Path("/etc/tosai")


def command(*args, policy=None):
    return subprocess.run(
        args, input=policy, check=True, capture_output=True, text=True, timeout=15,
    ).stdout


def read_config(path):
    values = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in {"TOSAI_WEB_BLOCKED_CIDRS", "TOSAI_WEB_DNS"} or key in values:
            raise ValueError("Expected one plain assignment for each fetch setting.")
        words = shlex.split(value)
        if len(words) != 1:
            raise ValueError("Expected one value per fetch setting.")
        values[key] = words[0]
    return values["TOSAI_WEB_BLOCKED_CIDRS"], values["TOSAI_WEB_DNS"]


def check_inventory(inventory, configured):
    required = [ip_network(value) for value in inventory]
    if not any(net.version == 4 for net in required):
        raise ValueError("The authoritative inventory must include Toshost IPv4 ranges.")
    covered = list(collapse_addresses(
        net for net in map(ip_network, map(str.strip, configured.split(","))) if net.version == 4
    ))
    for net in required:
        if net.version == 4 and not any(net.subnet_of(block) for block in covered):
            raise ValueError("The worker blocklist does not cover the Toshost IPv4 inventory.")


def policy_objects(raw):
    def normalize(value):
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, dict):
            return {
                key: None if key == "counter" and isinstance(item, dict) else normalize(item)
                for key, item in value.items() if key != "handle"
            }
        return value

    return [normalize(item) for item in json.loads(raw)["nftables"] if "metainfo" not in item]


def property_value(unit, name):
    return command("systemctl", "show", "--value", f"--property={name}", unit).strip()


def running_workers():
    listing = command(
        "systemctl", "list-units", "--type=service", "--state=active,activating,deactivating",
        "--plain", "--no-legend", "--no-pager", "tosai-web-fetch@*.service",
    )
    workers = {}
    for line in listing.splitlines():
        unit = line.split()[0]
        pid = property_value(unit, "MainPID")
        invocation = property_value(unit, "InvocationID")
        if (property_value(unit, "ActiveState") != "active"
                or not pid.isdecimal() or int(pid) <= 0
                or not re.fullmatch(r"[0-9a-f]{32}", invocation) or int(invocation, 16) == 0):
            raise ValueError(f"Cannot identify a running fetch worker for {unit}.")
        workers[unit] = (int(pid), invocation)
    if not workers:
        raise ValueError("No running fetch worker to verify.")
    return workers


def check_resolver(path, resolver):
    directives = [
        line.split("#", 1)[0].split(";", 1)[0].split()
        for line in path.read_text().splitlines()
    ]
    if [parts for parts in directives if parts] != [["nameserver", resolver]]:
        raise ValueError("The worker resolver file must name only the approved resolver.")


def check_workers(resolver, namespace, workers, proc=Path("/proc")):
    for unit, (pid, _) in workers.items():
        worker = proc / str(pid)
        if not namespace.samefile(worker / "ns/net"):
            raise ValueError(f"{unit} is outside the inspected firewall network namespace.")
        etc = worker / "root/etc"
        effective = etc / "resolv.conf"
        # Avoid following an absolute symlink back into the verifier's root.
        if (not stat.S_ISDIR(etc.lstat().st_mode)
                or not stat.S_ISREG(effective.lstat().st_mode)
                or not effective.samefile(CONFIG / "web-fetch-resolv.conf")):
            raise ValueError(f"{unit} does not expose the approved resolver bind mount.")
        check_resolver(effective, resolver)
        nss = etc / "nsswitch.conf"
        if not stat.S_ISREG(nss.lstat().st_mode):
            raise ValueError(f"Cannot inspect the resolver lookup order for {unit}.")
        hosts = []
        for line in nss.read_text().splitlines():
            database, _, sources = line.split("#", 1)[0].partition(":")
            if database.strip() == "hosts":
                hosts.append(sources.split())
        if hosts not in ([["dns"]], [["files", "dns"]]):
            raise ValueError(f"{unit} must use DNS directly for hostname resolution.")


def verify(inventory, resolver):
    cidrs, configured_dns = read_config(CONFIG / "web-fetch.conf")
    check_inventory(inventory, cidrs)
    if configured_dns != resolver:
        raise ValueError("Configured resolver differs from the approved resolver.")
    check_resolver(CONFIG / "web-fetch-resolv.conf", resolver)

    reference = command(
        "unshare", "--net", "sh", "-ec",
        "nft -f - && exec nft -j list table inet tosai_fetch",
        policy=rules(cidrs, resolver),
    )
    workers = running_workers()
    namespace = Path("/proc/self/ns/net")
    active = command("nft", "-j", "list", "table", *TABLE)
    if policy_objects(active) != policy_objects(reference):
        raise ValueError("Loaded nftables policy differs from the rendered reference.")

    firewall = "tosai-web-fetch-firewall.service"
    socket_unit = "tosai-web-fetch.socket"

    for unit in (firewall, socket_unit):
        if property_value(unit, "ActiveState") != "active":
            raise ValueError(f"{unit} is not active.")
    for name in ("Requires", "After"):
        if firewall not in property_value(socket_unit, name).split():
            raise ValueError(f"Socket lacks the firewall {name} dependency.")
    if "network-pre.target" not in property_value(firewall, "Before").split():
        raise ValueError("Firewall lacks ordering before network-pre.target.")
    if property_value(firewall, "Result") != "success":
        raise ValueError("Firewall load did not succeed.")
    command("systemctl", "is-enabled", "--quiet", socket_unit)
    check_workers(resolver, namespace, workers)
    if running_workers() != workers:
        raise ValueError("Running fetch workers changed during verification.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True, help="Approved Toshost CIDRs, one per line")
    parser.add_argument("--resolver", required=True, help="Independently approved public IPv4 resolver")
    args = parser.parse_args()
    try:
        inventory = [
            line.split("#", 1)[0].strip() for line in args.inventory.read_text().splitlines()
        ]
        verify(filter(None, inventory), args.resolver)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    print("PASS: local firewall, IPv4 inventory coverage, worker namespace, resolver mount and systemd checks.")
    print("Complete the host checklist for routing, live DNS/TLS, redirects and reboot evidence.")


if __name__ == "__main__":
    main()
