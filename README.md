# TosAI

An ops agent for Toshost. One orchestrator talks to three MCP servers, and every action that changes something waits for a human to approve it.

```
            ┌──────────── Orchestrator (src/tosai/orchestrator) ────────────┐
 CLI ─────► │ agent loop · LiteLLM routing + fallback · context compaction │
 HTTP API ► │ risk check → role check → HITL approval → signed token       │
            └──────┬───────────────────┬───────────────────┬────────────────┘
                   │ MCP (stdio)       │                   │
            mcp-infra (SSH)     mcp-browser (Playwright)   mcp-media (ComfyUI + ffmpeg)
                   └──────── core: policy · registry · approval tokens · audit chain ───┘
```

## Quick start

```bash
uv sync
# default model = local Ollama tos-pro-max (gpt-oss 20B, tools). --profile cloud|claude|smart for others.
uv run tosai servers                  # hosts from ../.localhost-dashboard/servers.json
uv run tosai check "systemctl restart nginx"
uv run tosai chat --role viewer       # read-only diagnostics
uv run tosai chat --role operator     # changes, each one approved by you
uv run tosai audit verify
uv run pytest
```

## Isolated pytest

Run this from the TosAI repository to test a clean copy of the current commit.

```bash
copy=$(mktemp -d)
git archive HEAD | tar -x -C "$copy"
(cd "$copy" && sh scripts/test-isolated.sh -q)
```

The runner requires a local Python 3.12+ and a warm uv cache for the locked
dependencies. It creates a fresh virtual environment inside the copy, checks
where `tosai` resolves before pytest collection, and removes the environment
on exit. To test staged changes, export the staged files into an empty directory
with an absolute prefix ending in `/` using `git checkout-index --all --prefix`.

## Web dashboard (`web/`)

Next.js 16 app in a Claude-style chat layout: a sidebar with New chat and Recents, a centered conversation, and replies rendered as markdown. Tool steps fold away, and approval cards appear inside the conversation. There are also pages for Approvals, Servers (with a policy checker) and the Audit log (admin only).

```bash
uv run tosai user add you@toshost.com --role admin --name "Your Name"   # asks for a password
uv run tosai serve                       # API on 127.0.0.1:8090
cd web && npm install && npm run dev     # http://localhost:3090 — /api/* is proxied to :8090
```

Sign-in uses email and password. Passwords are hashed with scrypt, and an account locks for 15 minutes after 5 failed tries. Each IP is also limited to 20 tries per 10 minutes. The session cookie is HttpOnly and SameSite=Strict, lasts 12 hours, and only its hash is stored. Writes made with the cookie must also send the `X-TosAI: 1` header, which protects against CSRF. Set `TOSAI_SECURE_COOKIE=1` when serving over HTTPS. Users are managed with `tosai user add|passwd|role|disable|list`. Bearer tokens (`TOSAI_API_TOKENS`) still work for scripts. API chats and events persist in SQLite. A restart closes any pending approvals and interrupts unfinished turns.

## Organizations

The first database open upgrades existing accounts, login sessions, chats, events and approvals into organization `1`, **Toshost staff**. The existing staff audit file and hashes are retained. Each client organization has its own audit chain.

A trusted local operator can run `tosai org-add NAME` and then `tosai user add EMAIL --org-id ID --role admin`. Give the account holder their organization ID for sign-in. Staff can leave the ID blank. The local `user add --platform-admin` option provisions a staff platform account. Its platform permission is separate from its org role, and existing accounts receive no platform privileges during the upgrade.

Client chat defaults to the managed local Ollama route and runs without staff tools. For a separate Cloud API, `TOSAI_MODE=cloud` turns off the staff API tool paths and legacy bearer tokens, including for staff platform accounts. Cloud and Staff require separate data directories. Client server tools and the isolated coding workspace are later phases.

## Managed providers and model routes

Set `TOSAI_PROVIDER_MASTER_KEY` in the API process environment before saving
credentials. It must be a Fernet key, generated with
`uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.
Keep it in the service secret store and retain a separate secure backup.
Only ciphertext and a short key hint are stored in SQLite. A missing or
incorrect master key makes saved credentials unavailable.

In **Platform admin**, add a provider, then add a model route that references it.
For compatible endpoints, use infrastructure you control or trust with client
prompts and credentials. **Test saved provider** and **Dry run saved route**
send a fixed test prompt, which can consume provider credits. Enabled routes
are available to authenticated organizations and appear in the model picker
for new chats. Route and provider edits apply to subsequent model calls,
including in existing chats. The catalog seeds a local route on first use.
Legacy Staff profiles remain available for Staff use.

## Plans and usage

Platform admins can create plans and assign them to client organizations from
**Plans**. An assigned plan limits model routes, accepted chat turns per rolling
minute, chat length, and account count. Existing unassigned organizations keep
their previous access until a plan is assigned. Server and tool entitlements
are stored for the later client tool phases.

The monthly token budget resets at the start of each UTC month. Each planned
organization can have one turn in progress. Once recorded usage reaches its
budget, the next turn is blocked. A turn already admitted can take the
organization over its budget. Token totals include estimates when a provider
omits usage for a reply. Costs use reported usage. **Usage** shows the monthly
totals, budget warnings, and daily breakdown by organization, route and provider.

## Security model

| Layer | Where | What it does |
|---|---|---|
| Command policy | `config/policy.yaml`, `core/policy.py` | Each shell command is classified as **read** (allowlisted, no `; | & $ >`), **change**, **destructive**, or **denied**. Denied commands never run. |
| RBAC | `roles:` in policy | `viewer` = read only, `operator` = changes, `admin` = destructive. In the API the role comes from the bearer token. |
| HITL | `orchestrator/agent.py` | Every change shows the exact tool call and arguments to a human first. |
| Approval tokens | `core/approval.py` | After a yes, the orchestrator mints an HMAC token bound to the tool, the exact arguments, the role and a 5-minute expiry. Each token works once. **The servers verify it themselves**, so a client can't skip approval, and the model never sees the `approval` field. |
| Host allowlist | `core/registry.py` | SSH only to hosts in `servers.json`, using your SSH agent or keys, with `known_hosts` checked. No passwords are stored. |
| Write paths | `writable_paths:` | `write_file` only writes under the listed paths, and it keeps a `.tosai-bak-<ts>` copy first. |
| Browser | `browser:` | Blocked domains, `file://` refused, never types into password fields. |
| Audit | `core/audit.py` → `data/audit.jsonl` | An append-only SHA-256 hash chain with secrets redacted. `tosai audit verify` finds any edited or deleted line. |

Keys: `TOSAI_APPROVAL_KEY` (otherwise `data/approval.key`, created 0600). Keep `data/` out of git.

## Config

- `config/models.yaml`: model profiles (`default`, `smart`, `local`), each with a fallback order, plus the compaction model and the step and token limits.
- `config/policy.yaml`: allowlist, denylist, roles, writable paths and browser rules.
- Env: `TOSAI_CDP_URL` (attach to your Chrome started with `--remote-debugging-port`), `TOSAI_COMFYUI_URL`, `TOSAI_MEDIA_DIR`, `TOSAI_SERVERS_JSON`, `TOSAI_DATA_DIR`.

## Not built yet

- Cloud video providers (Kling, Veo) in mcp-media. Only ComfyUI and ffmpeg exist so far, and they share the same submit/status job shape.
- The agent loop is plain Python, not LangGraph. Swap it in if you need graph checkpoints.

### Code projects

In Staff mode, set `TOSAI_PROJECT_ROOTS` to a colon-separated list of folders
before starting the API. The Projects sidebar lets staff browse those roots.
Cloud users on coding-enabled plans can group chats into projects. The existing
Cloud workspace still belongs to its chat.

The model picker applies changes to the next message. Code mode prefers
`route:code` when available. For catalogs with a local provider, TosAI seeds
the Code route with the bundled local fallback. Platform admins can put their
approved API models first, keep the local model as the last step, and add the
route to client plans. Project file tools are a separate build step.

### Chat attachment storage

1. Generate a dedicated Fernet key from the TosAI checkout with
   `uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.
   Run this in a private terminal and set the result as
   `TOSAI_ATTACHMENT_MASTER_KEY` in the API service's secret configuration.
   Keep it out of Git, logs, and support messages. A missing or invalid key
   disables attachments and shows a setup error in the composer.
2. Back up the key securely alongside your database recovery procedure. Keep
   it stable across restarts. Before rotating it, re-encrypt existing attachment
   blobs and extracted text with the replacement key as part of the rotation.
3. For images and PDFs, rebuild the sandbox image with
   `uv run tosai sandbox setup`. The build includes Pillow and pypdf and may
   fetch base images or packages. Set `TOSAI_WORKSPACE_DOCKER_SOCKET` and
   `TOSAI_WORKSPACE_IMAGE` to the printed values in the API environment
   (including the Staff Mac launch configuration if it sets these variables).
   Restart the API with the new pinned image ID. Cloud still requires gVisor.

Reuse the same persistent `TOSAI_DATA_DIR` across API restarts to retain
logins. Sessions expire after one idle hour or twelve hours from sign-in.

Cloud repository downloads default to a 25-second deadline. Set
`TOSAI_CLOUD_GIT_DOWNLOAD_SECONDS` to change it, within 1–120 seconds.

Authenticated chat owners can POST multipart `files` to
`/sessions/{sid}/attachments` and GET or DELETE
`/sessions/{sid}/attachments/{attachment_id}`. Deleting an idle chat also
deletes its attachments. Plan limits apply to each upload batch and to stored
attachments across the chat and organization. U1 stores attachments without
sending them to a model.

### Optional paid speech

Select an enabled OpenAI provider from the platform catalog with
`TOSAI_PAID_MEDIA_PROVIDER=PROVIDER_NAME`. Use the official OpenAI API and the
catalog's encrypted API credential. Enable Dictation in an eligible plan.
Microphone audio goes to OpenAI when the user presses Transcribe. TosAI keeps
the recording in memory for the request and returns the transcript as a draft
for the user to review before sending.

Enable Read aloud separately. Playback sends the selected, screened answer
text to the same provider. TosAI keeps returned audio in memory for at most
two minutes to reuse it for that answer.
