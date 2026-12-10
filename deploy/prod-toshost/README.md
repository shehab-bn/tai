# P2 production kit for tai.tos.llc

Preparation only. These commands are for the authorized operator, after a
staging dry run and rollout approval. The Ubuntu 24.04 target already serves
toshost.com and other live sites. Recheck the owner-provided memory, ports,
CPU architecture, Docker, nginx, UFW and TLS survey on the rollout day.

## Before the rollout

1. Build on native Linux amd64 with Node 22, an amd64 Docker daemon, and
   Docker Buildx. Pin the Python 3.13 Bookworm and uv images by registry digest in
   `TOSAI_PYTHON_IMAGE` and `TOSAI_UV_IMAGE`. Run
   `deploy/prod-toshost/build-release.sh /absolute/staging/release` from the
   reviewed revision. A separate native amd64 builder avoids consuming live host
   resources. If building on the target during an authorized window, use a
   locally provisioned Node 22 toolchain without upgrading the system Node.
   Verify build headroom separately from the runtime preflight. Send off-host
   builds through your approved artifact process. Runtime requires no host
   Python, Node, uv, Docker socket inside the app, or gVisor.
2. Set the DNS record for tai.tos.llc in Cloudflare. Verify it reaches this
   host and external HTTPS can use a certificate for exactly this name.
   Provision the certificate with the existing Certbot HTTP-01 webroot
   `/var/www/acme`. If initial issuance needs an HTTP vhost, back up conf.d
   first, provision only this hostname, and run `nginx -t` before reload.
   Use the installed Certbot renewal procedure. Never edit other vhosts.
3. Verify at least 944 MiB of available memory (768 MiB for the container
   plus 176 MiB of headroom) and confirm TCP 8090 is available.
   Confirm a new private bridge subnet overlaps no live network or route, and
   external access to its containers and port 8090 is denied. Review Docker's
   firewall integration independently of UFW. Verify the existing TLS
   `toshost.com` vhost actually returns 200. The loopback baseline probe skips
   certificate validation only for that existing origin. TosAI HTTPS checks
   still verify the certificate for `tai.tos.llc`.
4. Store the Cloud runtime settings outside the release at
   `/etc/tosai-prod/api.env` with root ownership and mode 0600. Generate
   independent provider and attachment keys. For MFA enrollment, generate
   and back up a separate `TOSAI_AUTH_MASTER_KEY`. Keep SSH, repo imports, web
   tools, connectors, sandbox execution and paid providers off during staging.
   Never reuse or mount a Staff registry, data directory, key, or agent socket.
5. Load the reviewed Docker archive locally and verify it matches `image-id`.
   For a first install, initialize the private state and bootstrap the initial
   Staff platform administrator using the image's supported CLI and the same
   state bind and runtime settings, with networking disabled. Enter the password
   interactively. A fresh API deliberately refuses startup without any account.
   For an upgrade, back up the stopped TosAI state with the release backup
   tooling. Keep the separate secrets backup and restore procedure available.

## Apply and verify

Set `TOSAI_BRIDGE_SUBNET` to the approved private IPv4 CIDR. Run
`deploy/prod-toshost/install.sh --apply /absolute/path/to/release`.
The shell writes only TosAI-owned paths, backs up conf.d before validation,
pins the immutable image, validates nginx before reload, and checks the original
site before and after. The API binds only to 127.0.0.1:8090 with a 768 MiB limit
and one CPU. The web app is static and uses no resident Node service.
The nginx block disables SSE buffering and preserves the API's short auth
request limits. Install and rollback to a previously active API both allow
60 one-second waits and up to 61 loopback health probes, capped at two seconds
per probe.

Repeat the checklist off-host, including a sign-in, cookie flags, rejection
without X-TosAI, an authenticated SSE session and resume. Confirm the actual
service is healthy and the exact revision is served. Compare nginx vhosts and
containers before and after. Watch available memory, OOM kills, TLS renewal,
and the existing sites before opening traffic.

The fetch worker template is a local fixture with no network. The install
script does not install the socket or service. Live fetching needs independent
egress rules and the full intended-host verification. Keep tools and worker off.

## Roll back

The install command prints its timestamped snapshot path. Use
`deploy/prod-toshost/rollback.sh --restore /opt/tosai/backups/SNAPSHOT`.
It restores only the TosAI vhost, API unit, container settings and static
release reference, validates nginx and checks toshost.com. If the old API
was active, rollback waits for readiness and runs the full TosAI smoke check.
The full conf.d archive is for comparison or manual recovery. The rollback does not rewind
SQLite. Restore the matching stopped state and keys separately if reverting
across an incompatible application or schema change.
