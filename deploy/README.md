# TosAI HTTPS deployment template

Deployment target: `SERVER_ID_PLACEHOLDER` in the Toshost registry.
Public hostname: `tosai.example.invalid`.

This template is prepared for local review. Select the registry server and
approve deployment separately before applying it.

1. Replace the hostname throughout [nginx.conf.example](nginx.conf.example)
   and set the certificate paths to the full chain and private key provisioned
   for that hostname. Include the file in Nginx's `http` context. The template
   serves HTTPS only and expects certificate provisioning outside this config.
2. Start a single API process with
   `TOSAI_SECURE_COOKIE=1 FORWARDED_ALLOW_IPS=127.0.0.1 uv run tosai serve --host 127.0.0.1 --port 8090`.
   Run the dashboard from `web/` using `npm run build` and
   `npm run start -- --hostname 127.0.0.1`. Use one local data directory owned by
   the account running the API and manage both processes with the host's service
   manager. Keep the service ports private and confirm that the host's model
   and tool dependencies are configured before enabling traffic.
3. Validate the resulting Nginx config with `nginx -t` before enabling it.
   Verify that HTTPS sign-in issues a Secure, HttpOnly, SameSite=Strict cookie,
   that unauthenticated API calls get HTTP 401, and that a signed-in chat stream
   delivers events incrementally and resumes after reconnecting.

Nginx sends `/api/` traffic directly to FastAPI, stripping the prefix as the
existing Next.js rewrite does. Requests keep their cookies, Authorization,
X-TosAI, and Last-Event-ID headers. Nginx replaces forwarding headers with
values from the connection so the API's login throttle uses the peer IP.
This template assumes Nginx receives client connections directly.

### Local ComfyUI worker validation

For a disposable local worker, run the launcher from an isolated working
directory using an already-installed ComfyUI and locally available models.
On macOS, mount a dedicated, capacity-limited scratch volume and create the
input, output, and temp directories on it before launch.

```sh
python /path/to/TosAI/scripts/run-comfyui-worker.py --seconds 180 --file-bytes 268435456 \
  --quota-volume /Volumes/ComfyScratch -- \
  /path/to/comfy-venv/bin/python /path/to/ComfyUI/main.py --listen 127.0.0.1 \
  --input-directory input --output-directory output --temp-directory temp
```

The deadline covers the entire worker process lifetime, including startup and
idle time. It ends the process group and exits with status 124. The operating
system caps each file written by the worker and its children. The mounted
filesystem provides the aggregate cap. With `--quota-volume`, the launcher sets
the worker's working directory and `TMPDIR` to the mount and applies Seatbelt
before starting the worker. Use terminal or piped output. The launcher rejects
output redirected to regular files, which would give the worker an already-open
file descriptor. The worker otherwise inherits the caller's environment.

The flag requires macOS and `/usr/bin/sandbox-exec`. It confines filesystem
writes. Provision separate controls for read access and networking as needed.
On other platforms, provide write confinement through the worker's OS or
container. Point any ComfyUI state or plugin caches that require writes to the
scratch volume.

On macOS, the opt-in test mounts a disposable 32 MiB disk image and runs the
launcher with `--quota-volume`.
The test checks that macOS blocks outside writes through absolute paths and
symlinks, overwrites and renames of outside files, and outside writes from a
child process. It also checks that combined writes hit `ENOSPC` and succeed
again after space is freed.

```sh
TOSAI_TEST_COMFYUI_QUOTA=1 uv run pytest -q tests/test_comfyui_quota.py
```

Run this command from an isolated source copy. The test uses a synthetic worker
and requires no ComfyUI installation.

### Managed model fallback

Set each route step's context limit for the deployed model. Configure a health
probe model for every enabled provider that has no route step. Probes run every
60 seconds using the configured model or the first configured route step.
Circuit state is kept in the API process. After three failures in 60 seconds
(or a credentials or credit error), chat and background probes skip that
provider for 60 seconds, then share a single recovery attempt.

Provider alerts appear in the API log. To also email staff, set
`TOSAI_ALERT_EMAIL` and configure a local SMTP relay on `127.0.0.1:25` to
accept mail from `tosai@localhost`. Email delivery is limited to one alert per
minute per API process. Alerts include provider or route identifiers and
failure categories. Usage records store reported tokens and calculated costs
when available. Attempts with missing provider usage leave those amounts
unknown. Prompts, answers, and credentials are excluded from the usage records.

### Coding workspace execution

An open coding workspace exposes file tools to tool-capable chat models on
coding-enabled plans. Each call rechecks ownership and the plan. Workspace
contents the model reads are sent to the selected model provider as part of
the chat.

Execution is opt-in. For local verification, set
`TOSAI_WORKSPACE_DOCKER_SOCKET` to the absolute Unix socket path of a dedicated
local Docker daemon, and `TOSAI_WORKSPACE_IMAGE` to a trusted, preloaded
`sha256:…` image ID with `/bin/sh` and `tar`. Use a dedicated Linux runner host
with no route to Toshost networks, including internal and production ranges,
and no access to staff credentials. Enforce this at the host network boundary
in addition to the container network policy. The launcher never pulls images.
The image must have no declared volumes.

Each run gets a disposable copy of the current chat's files, with no host
bind mounts, no external network, a read-only root and a tmpfs capped by the
plan's workspace storage limit. Execution changes disappear on exit.

Cloud mode (`TOSAI_MODE=cloud` or `TOSAI_CLOUD=1`) requires the Docker daemon
to register gVisor as `runsc`. If it is absent or container creation fails,
execution fails closed. Staff/local mode defaults to `runc` and can select
`runsc` with `TOSAI_WORKSPACE_RUNTIME=runsc`.

Each organization is limited by its plan's concurrent workspace run setting
(default one), and a single API process admits at most four runs across all
organizations. The runner uses fixed limits of half a CPU, 64 MiB of memory,
32 processes, 10 seconds of execution and 16 KiB of captured output. A time or output limit terminates the container
through the local daemon.

Use one API process per data directory and keep its execution ledger with
the API database. Before upgrading from a version without the ledger, stop
execution and verify there are no remaining `tosai-code-*` containers on
the dedicated daemon. The first run request after restart reconciles saved
slots before admission. An unresolved create remains charged even if a
container listing is empty. If Docker never acknowledges creation or
removal, leave the charge in place until an operator has quiesced the daemon
and verified that the request cannot still create a container.

To verify the local runtime, set both variables above and
`TOSAI_TEST_WORKSPACE_DOCKER=1`, then run
`sh scripts/test-isolated.sh -q tests/test_workspace_runner.py tests/test_workspaces.py`
from an isolated source copy. The tests verify the container limits and
exercise the model's file and run tools with mocked model responses.

## Email-only sign-in upgrade

Account emails are unique across organizations. The SQLite upgrade stops
if existing accounts share an email. Resolve each duplicate with a distinct
verified address before restarting, preserving account ownership and references.

### Cloud client SSH review

Client server registration accepts literal public IPv4 addresses and does not
connect. Cloud administrators can generate an organization key using
`POST /client/server-key/generate`, retrieve its public half with
`GET /client/server-key`, rotate using `POST /client/server-key/rotate`, and
revoke using `DELETE /client/server-key`. Supply a dedicated Fernet key as
`TOSAI_SSH_MASTER_KEY` through the service's secret manager. Install the
public key on the intended server using a dedicated diagnostic account.
Rotation and revocation also require removing the old public key from every
remote account where it was installed. Removing any server deletes the shared
organization key from TosAI. Remove its old public key from all remote
accounts and install a newly generated key on the remaining servers to
resume diagnostics.

Outbound SSH is disabled by default. Before enabling it, the deployment
network must block routes to Toshost networks and enforce the runner's egress
restrictions independently. Supply the complete Toshost public IPv4 ranges
as a comma-delimited `TOSAI_CLIENT_SSH_BLOCKED_CIDRS` value. Once authorized
to enable outbound SSH, set `TOSAI_CLIENT_SSH_ENABLED=1`. Organization admins
can discover, compare, and confirm the host fingerprint from the Servers page.
The page discovers a candidate with
`POST /client/servers/{id}/host-key/discover`, verify its fingerprint through
an independent trusted channel, and send it to
`POST /client/servers/{id}/host-key/confirm`. An unexpected key change blocks
execution. Discovery allows one in-flight probe and ten probes per rolling
hour per organization. Eligible Cloud chats can request uptime and root
filesystem usage for a registered server UUID. Both require human approval.
Plans govern concurrent commands, commands per rolling hour, timeout, and
output bytes. The API process allows up to eight simultaneous SSH operations
across commands and discovery. Keep outbound SSH disabled until independent
deployment egress enforcement has been verified.

Project test and build commands have a separate Docker profile. Set
`TOSAI_PROJECT_CHECK_MEMORY_MIB` (default 2048), `TOSAI_PROJECT_CHECK_CPUS`
(default 2), `TOSAI_PROJECT_CHECK_PIDS` (default 256), or
`TOSAI_PROJECT_CHECK_SECONDS` (default 600) in the API service environment.
Values must be positive integers, capped at 16384 MiB, 16 CPUs, 4096
processes, and 1800 seconds respectively. Output is streamed to chat and
capped at 16 KiB per command.

### Web tool egress (pending)

Web plan settings and the Brave Search key can be configured locally.
Chat web tools remain unavailable. The page downloader requires a nonempty
`TOSAI_WEB_BLOCKED_CIDRS` list, including Toshost's public and private
networks. This check complements the fetch service's network policy.

Before exposing either tool to chat, run downloads in a separate service
with default-deny outbound policy. Permit only DNS to its designated resolver
and HTTPS to permitted public destinations. Deny Toshost routes and address
ranges independently of application checks, across IPv4 and IPv6. Give the
worker no access to the Staff registry, SSH agent, workspace Docker socket,
or application database. Use a private local IPC channel to carry requests
and bounded responses. Use the existing offline parser for PDF bytes on the
application side of that channel.

Verify the network boundary using controlled fixtures before enabling chat
access. Record a permitted fetch and network-level denials for private,
link-local, and synthetic Toshost addresses, including after redirects.
