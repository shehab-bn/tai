# Standalone page fetch service

Run this service on a dedicated, console-managed Linux host or VM with no
Toshost private routes, peering, or VPN. The firewall is host-wide and drops
incoming connections and forwarded traffic. The service exposes a Unix socket
only. Chat has no client for this socket. The worker has no database, provider
keys, Docker socket, or staff mounts. PDF extraction is outside the worker.

Install TosAI into a root-owned virtual environment at /opt/tosai-fetch.
Create the tosai-fetch-client group and grant membership only to the eventual
trusted local broker. Copy the three units to the systemd system unit directory.
Create root-owned /etc/tosai/web-fetch.conf with TOSAI_WEB_BLOCKED_CIDRS set to
all Toshost ranges and TOSAI_WEB_DNS to a single approved public IPv4 resolver.
Put the same resolver in /etc/tosai/web-fetch-resolv.conf as a nameserver.
Use the same configuration to render the firewall before starting the socket:

```sh
set -a
. /etc/tosai/web-fetch.conf
set +a
/opt/tosai-fetch/bin/python -I -m tosai.orchestrator.web_fetch_firewall > /etc/tosai/web-fetch.nft
```

Install the firewall as the dedicated host's persistent boot policy before
allowing its uplink to carry traffic. The socket requires successful loading
of that policy. Do not run a firewall manager that flushes the policy while the
worker is running. Rebuild and reload the policy with the socket and workers
stopped when ranges change. The uplink must independently deny Toshost ranges
and have no connectivity to Toshost networks. This also covers upstream NAT
and routing that a local destination filter cannot verify. IPv6 egress is
denied. There is no proxy configuration.

The socket accepts one newline-terminated JSON object containing only a URL.
It returns the final URL, MIME, and base64 body, or a generic error. The
broker must treat all response fields as untrusted and enforce its own
response bounds. Keep chat disabled until the actual host and uplink have
been verified with a controlled permitted HTTPS fixture and denied probes,
including Toshost public and private ranges, metadata, IPv6, and non-HTTPS ports.

For an offline kernel check on Linux, render a fixture policy and pass it to
the test in a new network namespace. The addresses below are synthetic test
inputs. The test assigns them to loopback inside the namespace and checks
nftables counters. It sends no traffic to the public addresses.

```sh
TOSAI_WEB_BLOCKED_CIDRS=8.8.4.0/24 TOSAI_WEB_DNS=9.9.9.9 \
  /opt/tosai-fetch/bin/python -I -m tosai.orchestrator.web_fetch_firewall |
  sudo unshare --net python3 tests/web_fetch_kernel_probe.py
```

## Intended host verification checklist

Keep chat disabled until all checks pass. Run from the dedicated host's
console. Supply a current, independently approved inventory of all Toshost
public and private CIDRs, one per line, and the approved DNS resolver. The
script makes no network requests and leaves the host firewall unchanged. It
loads the reference policy only inside a temporary network namespace.

Before running it, open a local connection to the Unix socket from a second
console and hold it open without sending a URL. Run the verifier while that
socket-activated worker is alive, then close the connection. The verifier
fails if there is no running worker, a worker changes during inspection, or
it cannot inspect the worker through procfs. Each active worker must share
the inspected firewall namespace and see the approved resolver file through
its read-only mount. The worker's effective `nsswitch.conf` must use
`hosts: dns` or `hosts: files dns`. The live DNS capture below still verifies
actual lookups and any local hosts-file overrides.

```sh
sudo /opt/tosai-fetch/bin/python -I deploy/web-fetch/verify-egress.py \
  --inventory /path/to/approved-toshost-cidrs.txt --resolver APPROVED_IPV4
```

- [ ] **Loaded firewall and ranges.** Save the verifier result, full loaded
  ruleset, inventory revision, and upstream deny policy. Review other tables,
  network namespaces, IPv4 and IPv6 routes, policy routing, VPNs, peering and
  NAT. Confirm no route or translation into Toshost's networks and that the
  upstream deny covers the complete inventory. Check for staff mounts,
  credentials and agent sockets.
- [ ] **Network-layer denials.** Use the offline namespace probe above for
  synthetic Toshost, private and metadata addresses. On the intended host use
  approved controlled fixtures and firewall counters or flow logs to verify
  denials for Toshost destination classes, metadata, IPv6, non-HTTPS ports,
  and alternate DNS resolvers. Never send verification traffic to production
  Toshost addresses.
- [ ] **DNS and redirects.** Through the Unix socket as the broker identity,
  fetch a controlled HTTPS fixture and follow a permitted redirect to a
  second controlled hostname. Use DNS and connection evidence to confirm the
  approved resolver, pinned destination, and successful hostname validation.
  Verify refusal of a fixture with an invalid certificate, a redirect to a
  blocked address, and a chain exceeding three redirects. Check that refused
  targets receive no connection. Retain only fixture URLs and metadata.
- [ ] **Boot and failure behavior.** In a console-managed staging boot with
  upstream denies active, compare boot journal timestamps and uplink evidence.
  Confirm the policy is loaded before uplink traffic and before the Unix socket
  accepts requests. Rerun the verifier after reboot. In disposable staging,
  simulate a policy-load failure and verify the socket cannot accept a
  connection. Restore the policy and repeat the successful verification.

A chat that consumes web content remains tool-free on follow-up turns, including
after history compaction. Start a fresh chat to use tools again. Source chips
exclude local names and IP literals. Clicking one uses the browser's own
network and DNS rather than the fetch worker's egress policy.
