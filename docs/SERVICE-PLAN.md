# TosAI as a client service: plan (2026-12-09)

TosAI changes from an internal tool for Toshost staff into a **service that
Toshost clients pay for**. Clients use the TosAI chat (web, Mac app, Android
app). Toshost staff run it from an **admin panel**: AI providers, keys,
fallback order, plans and clients, all configured there instead of in YAML.

Goal: whatever happens to one AI provider (down, rate-limited, slow, out of
credit), clients still get a good answer without noticing.

---

## 1. Two kinds of people

| Who | Where they work | Can do |
|---|---|---|
| **Platform admin / staff** (Toshost) | Admin panel `/admin` | Providers, keys, routes, plans, clients, usage, system health, audit of everything |
| **Client organization** (a customer) | Chat, apps | Its own chats, its own servers, its own users. Roles inside the org: `viewer`, `operator`, `admin` (current role model, now per org) |

Rules:
- Every row of client data (chats, events, approvals, servers, keys, usage,
  audit) carries an `org_id`. Every query filters by it. A test must prove
  org A can never read or act on org B's data through any endpoint.
- Platform admin is a separate flag, not an org role. An org `admin` is NOT a
  platform admin.
- Client orgs **never** get access to Toshost's own servers or the Mac's
  ssh-agent. See section 5.

## 2. Admin panel (platform admin only)

1. **AI providers**: add or edit a provider: type (OpenAI API, Anthropic API,
   Google Gemini API, OpenRouter, any OpenAI-compatible URL, Ollama / vLLM node),
   base URL, API key, cost per 1M input and output tokens, max concurrent
   requests. Buttons: *Test now*, *Disable*. Shows status (up / slow / down),
   p50 latency, error rate over the last hour, and key last used.
   - Keys are encrypted at rest (master key from env or a key file outside
     the DB, never in the DB, never returned by the API after saving; the UI
     shows only the last 4 chars).
2. **Model routes** (what clients pick, e.g. *Fast*, *Smart*, *Private/local*):
   an ordered list of provider+model steps, each with timeout, max retries,
   and whether it may be used for tool calls. Drag to reorder. A *Dry run*
   button sends a test prompt through the whole chain and shows which step
   answered.
3. **Plans**: which routes a plan may use, monthly token budget, requests per
   minute, max chat length, which tools are on (chat only, browser, media,
   own-server tools), number of users and servers.
4. **Clients (orgs)**: create, assign plan, suspend, see users, usage this
   month, reset a user's password, sign-in history.
5. **Usage and cost**: tokens and cost per org, per route, per provider, per
   day; top spenders; budget alerts.
6. **System**: health of API, DB, each provider; app versions (minimum
   supported Mac/Android version, so old apps are told to update);
   maintenance banner text; full audit log with filters.

Every change in the admin panel is audited (who, what, before/after, with keys
redacted).

## 3. Fallback engine (the core of "best AI experience")

Config moves from `config/models.yaml` into the DB (YAML stays as the
first-run seed). The router reloads it without a restart.

For each request:
1. Pick the client's route, then filter steps by the plan and by what the
   request needs (tool calls → only tool-capable steps; long context → only
   steps whose context fits).
2. Skip steps whose provider is **open-circuit** (circuit breaker: after N
   failures in M seconds, skip that provider for a cool-down, then let one
   probe request through).
3. Try the step. Fail over to the next step on: timeout before first token,
   HTTP 429 / 5xx, auth or credit errors (also alert staff), empty reply,
   broken tool-call JSON.
4. If a stream fails **after** text was already shown, retry once on the next
   step with "continue from here" and mark the reply as resumed; never
   silently duplicate text.
5. Record per request: org, user, route, every step tried, the step that
   answered, latency, tokens in/out, cost. This feeds health, usage and
   billing.
6. Background health probe every 60 s for each enabled provider (cheap
   request), so the breaker opens before clients hit a dead provider.
7. If **all** steps fail: friendly message to the client, alert to staff
   (Telegram/email), and the request is logged.

Tests: fake providers that time out, return 429, break mid-stream, or return
bad tool JSON; prove the right fallback happens and usage is recorded once.

## 4. Allowed AI backends (important)

Use only **official, paid API access with commercial terms**: OpenAI API keys,
Anthropic API keys, Google Gemini API keys, OpenRouter, or our own models
(Ollama / vLLM on our GPUs).

Do **not** put a personal ChatGPT / Codex / Claude / Gemini subscription
login (OAuth, CLI login, browser session, cookie) behind the service to answer
clients. That breaks those products' terms. It is the same thing that got
the Antigravity account banned. "Codex" for clients means OpenAI's coding
models through an **OpenAI API key**, not the ChatGPT app login.

## 5. Client servers (server tools)

Today `servers/infra.py` uses the Mac's ssh-agent, which can reach all of
Toshost's production servers. That must never be reachable by a client.

- Keep **two deployments**: *TosAI Staff* (today's setup, internal only,
  Toshost servers) and *TosAI Cloud* (client service). Separate data
  directory, separate DB, no ssh-agent, no `servers.json` registry.
- In TosAI Cloud each org adds its own servers. TosAI generates a per-org SSH
  key pair; the client installs the public key (we show the one-line command).
  The private key is encrypted at rest like provider keys.
- Same policy engine (allowlist, deny rules, approvals, audit), applied per org.
- Tool processes for an org run isolated (per-request process, time and file
  limits as already built; later containers).

## 6. Apps (Mac, Android)

- For clients, the apps are **clients of TosAI Cloud** (HTTPS). They do not
  start a local API. The current Mac app work (starting the local API) becomes
  "Staff/local mode" and stays a hidden option.
- Login: device tokens (hashed, revocable, expiring, audited), stored in
  Keychain / Android Keystore. Approvals on a phone need biometric unlock.
- App checks the server's minimum version and asks the user to update.

### Native chat attachments (U4 design)

Use the macOS system file picker (`NSOpenPanel`) and Android's Storage
Access Framework (`ACTION_OPEN_DOCUMENT`) for user-selected files. Stream
only the selected files over HTTPS to the existing multipart chat attachment
API, then send the returned IDs in `attachment_ids` with the message.
Show the server's plan limits, upload progress, errors, and attachment notices.
Reload attachment metadata from the chat and use the authenticated download
route. Preview only server-validated raster images.

**Device authorization.** Cloud Mac and Android use device bearer tokens for
upload, metadata lookup, download, and delete through the shared attachment
handlers. The Staff Mac dashboard keeps web-session authentication. Require
Cloud HTTPS, a supported app version, an active device session and account,
and `X-TosAI: 1` for writes. Device tokens grant no access to admin, approval,
or workspace routes. Resolve org and user from the authenticated session and
check chat ownership on every operation, including message send and recall.
Downloads and previews use the configured HTTPS origin and reject redirects.
Cancel transfers and clear local attachment drafts, previews, and retry state
on sign-out or account switch.

Validate the device session before reading the multipart body. After parsing
and screening, recheck the current session, account, org and chat ownership
inside the same SQLite write transaction that saves the encrypted attachments,
charges storage quota, saves the upload receipt, and writes the accepted-upload
audit record to the authoritative audit store. Preserve the organization audit
chain. If the audit write fails, roll back the entire transaction. Return success
only after commit. Serialize the authorization check against revocation and
account changes. If revocation commits first, reject
the upload and release temporary files and the upload slot without saving or
charging storage. If the upload commits first, later requests with the revoked
token fail, and the saved attachments remain available to the authorized owner.
Keep the existing upload deadline, screening, quota, and audit rules.

**Retrying a native upload.** Generate a random idempotency key for each selected
batch before sending it. Preserve the key and the same file selection across
ambiguous failures, backgrounding, and reopening the chat, using app-private
storage. Resend the same multipart batch and key to the upload route. Scope the
receipt to org, chat, and user, and bind it to a server-computed fingerprint
of the ordered file names and original bytes. A replay with matching input
returns the original attachment IDs after fresh authorization and ownership
checks. Different input with the same key returns a conflict. Every retry obeys the usual request size and file-count limits, multipart body
deadline, and upload rate and concurrency limits before returning a receipt. A
matching retry of a committed batch incurs no additional storage quota charge
and creates no second accepted-upload audit record. Enforce a unique scoped
receipt key so concurrent requests commit at most once. Keep receipts for the life of the chat, including tombstones
for deleted files. A replay reports deleted IDs as unavailable and never
recreates them. Delete receipts with the chat. Keep keys, fingerprints, and
file contents out of audit records.

**Required tests before implementation ships.**

- For upload, metadata lookup, download, delete, send with attachment IDs,
  follow-up recall, and upload replay, test the authorized owner, another
  organization, another user in the same org, and a different chat owned by
  the same user. Verify no disclosure, mutation, or model dispatch of foreign
  attachments.
- Test plain HTTP, unsupported versions, expired and revoked device tokens,
  missing write headers, and denied access to privileged routes. Revoke a
  device session during a paused body read and again after screening but
  before save. Assert cleanup, no attachment or receipt, and unchanged storage
  quota. Verify the commit-first outcome separately.
- Test picker cancellation, interruption before save, loss of the response
  after commit, concurrent identical retries, mismatched input, app
  backgrounding, and reopening a chat. Verify stable IDs and one quota charge
  and accepted-upload audit record. Test replay after attachment or chat
  deletion, redirect refusal, and local state cleanup on account switch.
- Inject a crash after the upload transaction commits and before the response
  is sent. Restart against the same database and verify that the accepted-upload
  record is available in the organization audit export and the audit chain
  verifies before replay. Retry the batch and assert the original IDs, one
  storage charge, and one accepted-upload record. Simulate an audit write
  failure and assert that attachments, receipt, and quota changes roll back.
- With a valid receipt, test an oversized replay, a stalled body, and a
  rate-limited retry. Assert the normal limit errors and verify that the saved
  IDs, storage charge, and accepted-upload audit record stay intact.

Mac and Android use the shared attachment API. Keep the SQLite database and
legacy JSONL audit files together when backing up or restoring TosAI. New audit
entries are stored in SQLite and continue from the last legacy hash. Stop old
TosAI processes before upgrading so they cannot append to the legacy prefix.

## 7. Billing (later)

Sell TosAI plans as products in WHMCS (my.toshost.com). WHMCS module hooks
create, suspend and terminate the org and set its plan. Usage numbers come
from section 3. Single sign-on from the client area comes later.

---

## 8. Coding (launch feature)

Clients can ask TosAI to write, fix and explain code, and to run it safely.

- **Coding route** in the admin panel (e.g. *Code*): code-strong models via
  official APIs first, our own coder model as the last fallback. Same
  fallback engine as section 3.
- **Code workspace** per chat: an isolated sandbox (container or microVM)
  with its own files. TosAI can create/edit files, run code and tests, and
  show diffs. Limits per plan: CPU, RAM, disk, run time, number of
  workspaces. **No network by default** (package installs only through an
  allowlisted mirror/proxy); never any route to Toshost internal networks or
  other orgs' workspaces. The workspace is deleted after N days idle.
- **Download / upload**: client uploads a zip or files; downloads the result
  as a zip. Git connect (client's own GitHub/GitLab token or deploy key,
  encrypted like other keys) comes after launch.
- **Code → server**: copying files or deploying to the client's server is a
  server tool (section 5), so it needs approval and is audited.
- Tests: sandbox cannot reach the network, the host, other workspaces or
  Toshost IPs; limits kill runaway code; files from one org are never visible
  to another.

## Build order

| Phase | Work | Done when |
|---|---|---|
| 0 | Commit or park the current Mac app work; fix item 4 (last-admin guard + enable) | tests green |
| 1 | **Orgs + platform admin**: `orgs` table, `org_id` everywhere, platform-admin flag, migration that puts existing data in a "Toshost staff" org | isolation tests pass for every endpoint |
| 2 | **Providers + routes in DB**, encrypted keys, admin panel pages for both, router reads DB, hot reload | can add a provider in the UI and chat through it |
| 3 | **Fallback engine**: circuit breaker, health probes, failover rules, usage records | fake-provider failure tests pass |
| 4 | **Plans, quotas, usage dashboard** | over-budget org is stopped with a clear message |
| 5a | **Code workspaces** (sandbox, file edit, run, diff, zip in/out) | sandbox escape/network/limit tests pass |
| 5 | **Per-org servers** with generated keys (TosAI Cloud mode) | org A can't see org B's servers; no ssh-agent in Cloud mode |
| 6 | **Apps as Cloud clients**: device tokens, Mac app client mode, Android | sign in from app, chat, approve with biometrics |
| 7 | **Deploy TosAI Cloud** (owner picks the server) + WHMCS link | owner approval |

## Launch checklist for server tools (must all pass before phase 7)

- Cloud mode starts with **no** ssh-agent, no `servers.json`, no Toshost keys
  reachable (test fails if `SSH_AUTH_SOCK` or the registry is visible).
- Per-org SSH key pair generated by TosAI; private key encrypted at rest;
  client can rotate or revoke it; removing a server deletes its key.
- Host key pinned on first connect (shown to the client to confirm); a changed
  host key blocks the connection.
- Org A cannot list, run on, or approve anything for org B's servers (tests
  for every endpoint and every tool).
- CHANGE / DESTRUCTIVE commands always need approval by an org member whose
  role allows that risk; approval tokens are bound to org + server + command.
- Per-org limits: concurrent commands, command timeout, output size, commands
  per hour (by plan).
- Outbound connections from the tool runner only to the org's registered
  server addresses (no scanning or pivoting to other IPs, including Toshost
  internal ranges).
- Every command is in that org's audit log; the client can view and export
  their own audit.
- Terms of service for clients: they confirm they own or are authorized to
  manage each server they add.

## Open decisions for the owner

1. ~~What do clients get first?~~ **Decided 2026-12-09: chat + coding +
   tools on their own servers at launch** (see section 8). Phase 5 is required before launch, not
   optional. Server tools are gated per plan (e.g. a chat-only plan and a
   chat + servers plan), and the launch checklist below must pass.
2. Which providers to pay for at launch (at least two different companies,
   so one outage never takes TosAI down), plus our own Ollama as a last
   fallback.
3. Which server hosts TosAI Cloud (phase 7).
