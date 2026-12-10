# TosAI release readiness

The repository has the assets for a controlled staging dry run. The proposed
tai.tos.llc target has its own [preparation kit](../deploy/prod-toshost/README.md).
The production scripts have never run. The static export, shell syntax and
nginx configuration were checked locally using synthetic TLS. Verify the
host's memory, network isolation, certificates and rollback on staging before
considering any rollout. Customer
launch still requires the owner to choose the target and verify the runtime
and network boundaries in the deployment checklist.

| Workflow | TosAI today | Gap versus ChatGPT or Claude workflows |
|---|---|---|
| Chat, memory, and uploads | Managed routes, custom instructions, saved memory, and scoped attachments | Configure official paid model keys. Verify chosen models' multimodal behavior and native device recovery. |
| Code projects | Guarded files, human diff approval, and offline checks | Cloud requires a verified gVisor runner. Cloud dependency installs, Git patches, and Code Mode 7c remain unavailable. |
| Data analysis | Staff chat uses a pinned offline image, owner approval for each run, daily run and per-run time limits, audited outcomes, and validated result attachments. CSV/XLSX inputs are read-only, and XLSX macros, external links, and formulas are refused. | Cloud analysis remains disabled pending gVisor validation. Verify the declared image and read-only mounts on the intended Staff runtime before enabling the plan. |
| Voice and images | Plan-gated adapters | Live provider, device permissions, and playback need validation. |
| Search and research | Tested with simulated transports | Chat egress stays off pending intended-host verification. |
| Sharing, artifacts, schedules | Plan-gated workflows | Verify SMTP delivery if enabled and validate usability on target devices. |
| Provisioning | Admin-managed accounts | Owner must approve pricing, legal text, and the signup/email design before opening self-service. |

## Approved local browser fixes

- `1e27f26` enables SQLite WAL with a five-second busy timeout and reuses
  the Account Security connection for plan lookup. It also aligns Chat data
  with the Settings column and explains when Custom instructions and Saved
  memory are unavailable. The Chromium retest on port 3090 loaded seven
  model options, verified the Settings changes, and recorded no SQLite lock
  errors. The authenticated retest used disposable state.
- `f770347` serializes the legacy Connectors upgrade and rechecks the schema
  under the write lock. In the port 3090 Chromium retest against a disposable
  legacy database, both first-open requests returned 200 and SQLite added
  `ciphertext` once. Neither local API log showed duplicate-column or SQLite
  lock errors. The usual local API was restarted and its health check passed.

## Staging dry-run prerequisites

These two fixes leave no known blocker to a controlled staging dry run.
Before starting, select an approved staging environment separate from the
live Toshost host. Build the reviewed release off-host with pinned image
digests, provision staging-only DNS, TLS, keys and synthetic state, and
confirm memory headroom, loopback port availability and an isolated Docker
subnet. Prepare a state backup and matching rollback before applying the
release. Use the staging hostname and paths in place of the production
values in the P2 kit.

Use the dry run to verify service startup, TLS and sign-in, write protection,
SSE resume, backup and restore, rollback, and resource headroom. Keep live
web, connectors, Cloud SSH, paid providers, and Cloud sandbox execution off.
Intended-host egress verification and Cloud gVisor validation are separate
enablement gates for those features.

## Analysis staging

For local runner verification, `TOSAI_ANALYSIS_STAGING_DIR` can point to a
private directory shared with the dedicated Docker VM. The runner creates a
temporary subdirectory and mounts only the validated datasets at `/inputs`
read-only. Set `TOSAI_ANALYSIS_IMAGE` to the immutable ID from sandbox setup
and configure the attachment master key. Create a plan with **Staff data
analysis** enabled and set its UTC daily run count and maximum seconds per
run. Set `TOSAI_STAFF_ANALYSIS_PLAN` to that plan's name on the Staff service.
This applies the analysis limits without assigning client-plan restrictions
to Staff chats. Both the requester and the approving chat owner must have
operator or admin access. Use a synthetic dataset first and verify an
approved run, its output downloads, and its organization audit entry.

## First hour after provisioning

Follow the [deployment checklist](DEPLOY-CHECKLIST.md). Start with production
features switched off. Verify loopback and HTTPS behavior, a sign-in, an
authorized chat, and a restore drill before opening traffic. Keep live web,
connector and Cloud SSH integrations off pending their network evidence.
Ensure the approved launch scope includes the service plan's server-tool
requirements before admitting customers.

## Remaining interface checks

Platform settings announce the access check while the page loads. A full
keyboard, mobile, and light/dark pass across signed-in screens is still open.
No Cloud analysis capability follows from the Staff Colima verification.


## Overnight continuation

The latest [overnight summary](OVERNIGHT-LOG.md#latest-continuation-summary)
lists completed layers and release gaps. Default-off plan gates protect the
new customer features. Treat the separate deployment kit, private accounts,
live providers and external connectors as independent checks.

Before requiring privileged MFA, enroll and verify recovery for all affected
accounts. Provision a distinct authentication master key and include it in
the private key backup. Password recovery mail remains disconnected and
native sign-in does not have an OTP entry screen yet.

Desktop pairing and the browser extension are prototypes. There is no remote
desktop edit or command dispatch and no production model-to-browser action
channel. Keep signing, packaging and client rollout disabled pending the
required validation.
