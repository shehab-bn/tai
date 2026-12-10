"""Run inside a fresh Linux network namespace, with nft policy on stdin."""
import json
import socket
import subprocess
import sys


def counters():
    chain = subprocess.check_output(["nft", "-j", "list", "chain", "inet",
                                     "tosai_fetch", "output"])
    return [expr["counter"]["packets"]
            for entry in json.loads(chain)["nftables"]
            for expr in entry.get("rule", {}).get("expr", []) if "counter" in expr]


def probe(address, port):
    subprocess.run(["ip", "address", "add", f"{address}/32", "dev", "lo"], check=True)
    with socket.socket() as sock:
        sock.settimeout(0.15)
        assert sock.connect_ex((address, port)) != 0


def main():
    # The namespace has no uplink and no default route.
    assert len(subprocess.check_output(["ip", "-o", "link", "show"]).splitlines()) == 1
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    subprocess.run(["nft", "-f", "-"], input=sys.stdin.buffer.read(), check=True)
    for address in ("8.8.4.4", "10.11.12.13", "169.254.169.254"):
        before = counters()
        probe(address, 443)
        after = counters()
        assert after[0] > before[0] and after[1:] == before[1:], (address, before, after)
    before = counters()
    probe("1.1.1.1", 80)
    assert counters() == before
    probe("1.0.0.1", 443)
    assert counters()[3] > before[3]
    print("Kernel policy denied synthetic Toshost, private, metadata and non-HTTPS traffic.")


if __name__ == "__main__":
    main()
