# Overnight parity run

## Latest continuation summary

The remaining queue was worked in the requested order with local commits.
D1 remains available for Staff only. The P2 kit is staging material and has
never run against the target. Web search, research egress, Cloud SSH, and
Cloud analysis retain their existing launch gates. Phase 7, WHMCS, Code Mode
7c, and native upload follow-ups stayed on hold.

| Queue item | Result | Remaining release work |
|---|---|---|
| K1 and S2 | Scoped Brain upload, approved exact FAQ answers, guarded retrieval, and an optional official Gemini adapter | Live admitted embeddings, semantic answer reuse, real fetch and search transport, intended-host egress |
| S3 and G1 | Encrypted provider key pools, per-key fallback and spend admission | Gateway upstream attestation, model discovery, broader abuse controls and spend alerts |
| S5, S6 and S4 | Opaque display catalog, power tiers, safe live progress, owner Stop and versioned answer presentation | Prove real latency and cancellation, provider connection pooling and hedging, manual quality review |
| G2 and G3 | Web MFA, hashed recovery, session controls, scoped chat management, text export and feedback | Live email and email verification, native OTP entry, change email, chat edit/regenerate, branching and PDF export |
| P2 | Off-host API image recipe, static web output, loopback service, TLS config and rollback | Ubuntu staging, TLS and firewall inspection, restore drill, resource headroom and owner authorization |
| G4–G8 | Templates, primary English and Bangla UI, bounded export/retention, health metrics, CI and browser smoke | Full translation and accessibility pass, complete export/delete, backup and observability integrations, hosted CI and full release coverage |
| G9–G12 | Spend-capped chat API, support, isolated offline shell, suspension and optional content review | Webhook egress, legal review, device installation and moderation-provider verification |
| K2–K5 | Reviewed skill versions, curated bundle grants, scoped device pairing, and a local-only scroll prototype | Verified skill script execution, live plugin transports, signed desktop distribution with approval and sandboxing, and a production extension loop |

### Continuation commit index

| Step | Local commits |
|---|---|
| K1 | `7f1a9c8`, `4b69c09`, `56068d2` |
| S2 | `00c5451` |
| S3 | `674f6bf` |
| G1 | `0e35351` |
| S5 | `1d42ef5` |
| S6 | `c28597e` |
| G2 | `ab1486b` |
| G3 | `0a41527` |
| S4 | `16a2215` |
| P2 | `8b2c6c1` |
| G4–G8 | `8553bbf`, `ae7c239`, `7966c22`, `de623db`, `d4f1258` |
| G9–G12 | `9471c79`, `1064793`, `d078ffa`, `021be3a` |
| K2–K5 | `e3a96ac`, `2cf7e44`, `63b51ec`, `8ac526c` |

No production contact, deployment, SSH, real provider calls or live web
egress occurred. The actual Staff registry remained present on the Mac. Test
processes used isolated fixture registries and never opened that file.
The earlier K1 commits had a file-selection overlap and were repaired by
the verified companion commits in the same branch. History was not rewritten.

## D1 follow-up · pinned analysis runtime

Plan: build the analysis image separately, select it by immutable ID, and
verify the existing Docker isolation boundary with synthetic inputs offline.

Sandbox setup now prints a separate `TOSAI_ANALYSIS_IMAGE` setting. The
cached image passed local Colima probes for import and CSV processing, no
network interfaces beyond loopback, dropped capabilities, a read-only root,
timeout, OOM termination and output overflow. The setup builds were mocked.
Colima uses runc. Cloud still requires gVisor, which was unavailable locally.

The runner currently stages its input in disposable scratch. D1 chat tools
remain unavailable pending immutable input mounts, dataset and output
screening, attachment storage and rendering, Staff approval, and plan
controls and audit. The readiness report records those launch gaps.

## Latest summary · P1 staging preparation

Prepared a fresh Ubuntu staging release and owner checklist. Customer launch still requires approved pricing and legal text, configured providers, and actual host verification. Signup remains admin-managed, and live web egress remains disabled. No target host or external provider was contacted.

## Final summary

| Step | Local commit | Result |
|---|---|---|
| M1 | `015a479`, `377cf33`, `e1a487e` | Custom instructions, confirmed memories, JSON export and bulk deletion |
| D1 | Skipped | No offline analysis image with pandas and XLSX dependencies |
| A1 | `2573f57` | Versioned artifacts and inert HTML/SVG previews. Mermaid supports a small flowchart subset |
| S1 | `95fe70f` | Frozen, encrypted chat shares with revocation and opt-in public images and downloads |
| T1 | `8fcb628` | Read-only terminal panel and Stop for the current sandbox run |
| X1 | `3dd020d` | Scheduled prompts with ordinary chat quotas and no tool dispatch |
| V1 | `72f1724`, `d2094d8` | Dictation and read aloud through an official, mocked paid-media adapter |
| I1 | `811b3ab` | Generated images use the guarded attachment store and offline parser |
| C1 | `032bc00` | Connector catalog, platform allowlist, grants and approval path. Live transport stays disconnected |
| R1 | `5b6e00a` plus the final recovery commit | Bounded, cited research reports. No live web transport is wired |

The final offline inventory passed **402 pytest tests, with 13 skipped**. The
macOS Git fixture runs separately under its own Seatbelt profile because macOS
rejects nesting it under the offline suite's profile. The real staff registry
remained in place and was never opened. The production web build, Bun
typecheck, and **29 web tests** passed. A synthetic Chromium check verified
script refusal and storage isolation in the artifact iframe.

All new plan flags default off. Existing plan assignment still excludes the
Staff organization. Live web, research and connector egress remain unverified
and disconnected. The provider tests were mocked. Physical microphone and
playback tests, live paid-media compatibility and SMTP delivery remain open.
P1 was skipped. Phase 7, WHMCS, native U4 follow-ups, and Code Mode 7c stayed
untouched. Nothing was deployed. No external destinations were contacted and
no restricted files were accessed.

P1, Phase 7, WHMCS, and Code Mode 7c are outside this run. Live web egress remains pending.

## M1a · Custom instructions

Add authenticated, per-account settings with a default-off plan toggle and bounded text. Fence preferences during generation and keep personalized chats tool-free, including after compaction, so persisted model replies cannot carry instructions into a later tool-capable request.

- Added owner-scoped preferences, the Settings editor, a plan toggle, and aggregate platform-admin counts. Writes are audited without the preference text. Both fields are capped at 1,500 characters and screened for credentials.
- The full test inventory passed across two invocations with 373 passed and 13 skipped. The macOS Git fixture needed its own sandbox because nested Seatbelt profiles fail. The staff registry stayed in place and was never opened. The production web build, Bun typecheck, and 20 web tests passed.
- Personalized chats remain tool-free even if preferences are subsequently cleared. Staff has no assignable plan through the existing UI, so the default-off feature stays unavailable to Staff.
- Commit `015a479` contains M1a.

## M1b · Confirmed memory

Use a model proposal with no automatic save. Give proposals a short expiry, screen text before persistence, enforce user and organization caps in the write transaction, and reuse the tool-free personalization boundary for recall.

- Model proposals expire after ten minutes and require a separate authenticated Save action. Saved entries can be edited or deleted. The plan editor controls both quotas and shows usage. Tests cover confirmation, replay, cross-org refusal, secret refusal, quota, and body-free audit records.
- Offline checks passed with 374 pytest passes, 13 skips, and the Git fixture run separately as before. The web build, Bun typecheck, and 20 web tests passed. A saved preference or memory disables tool dispatch for that chat, including the model's memory proposal tool on later turns.
- Commit `377cf33` contains M1b.

## M1c · Export and forget

Export only the authenticated owner's saved memories. Forget saved entries and pending proposals together and audit the operation without retaining their text.

- Export and forget are available after plan revocation. Tests verify account scope, write-header enforcement, pending proposal cleanup, and audit counts. Existing chat messages remain in chat history.
- Offline checks passed with 375 pytest passes and 13 skips across the main suite and separate Git fixture, plus the production web build, Bun typecheck and 20 web tests.
- Commit `e1a487e` contains M1c.

## D1 · Data analysis

Blocked offline. Colima's cached Python image has no pandas, NumPy, matplotlib, or openpyxl. The local package cache lacks pandas and openpyxl. A pinned analysis image with all required dependencies is needed to exercise the actual input parser and execution boundary. No analysis route or tool was enabled.

## A1 · Artifacts

Store bounded versioned artifacts under the chat owner and organization. Accept model proposals as text blocks and let the user save them. Generate inert previews in a sandboxed, network-disabled document. Keep the original source in the Code view and serve downloads as text attachments.

- Artifact previews run without script or same-origin permissions in `srcdoc`, and the server strips capabilities such as navigation, resource loading, event handlers, and embedded HTML in SVG. Tests cover sanitizer output and iframe attributes. This supports static HTML and SVG and a small Mermaid flowchart subset. Full Mermaid syntax and a browser runtime test of parent isolation remain unverified.
- Offline checks passed with 377 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck and 22 web tests.
- Commit `2573f57` contains A1.

## S1 · Share chat snapshots

Keep shares owner-scoped, encrypted, hash-addressed, and revocable. Put the public token in the URL fragment and send it to the API in a request body so it stays out of access URLs. Limit snapshots to plain chats and require explicit consent for images or downloads.

- Shares default to seven days and exclude project chats, tool-derived chats, personalized chats, and content after the first private marker. Images and supported downloads are opt-in. Snapshots require the existing attachment encryption key. PDFs are excluded from public downloads because the original may contain data outside the extracted text.
- Tests covered frozen snapshots, secret refusal, owner and org scope, token hashing and audit redaction, active-link and view quotas, rate-limit responses, expiry, revocation, security headers, and raster-only previews. Browser CSP and download interaction remain unverified.
- Offline checks passed with 379 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck, and 24 web tests.
- Commit `95fe70f` contains S1.

## T1 · Live project checks

Add a read-only terminal panel with bounded, ANSI-stripped output. Bind Stop to the authorized owner and exact execution ID. Keep Docker cleanup and slot accounting in the runner.

- Output is streamed as plain text with incremental control-sequence stripping and a 16 KiB cap. Stop is bound to the chat owner and current run, and cleanup stays with the Docker ledger. Tests covered split escapes, cap, cross-org and CSRF rejection, and prompt cancellation of a synthetic child. The Stop button was tested with a simulated Docker run, not interactively.
- Offline checks passed with 382 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck, and 25 web tests.
- Commit `8fcb628` contains T1.

## X1 · Scheduled tasks

Schedule an authenticated user's prompt in SQLite. Admit it against ordinary chat limits, run a managed model without tools, and save a private chat. Skip missed intervals and make email optional through the existing local relay, without sending prompt or response content.

- Scheduled prompts share ordinary chat admission. Prompt and optional saved memory are the only inputs. Scheduling never supplies model tools or executes returned calls. Quotas, denied operations, status, and chat references are recorded without prompt bodies in audit.
- The scheduler skips missed intervals and keeps previously saved chats when a schedule is paused or deleted. Only generic email notices can use the optional local SMTP relay. SMTP delivery and timing across a real overnight restart remain unverified.
- Offline checks passed with 384 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck, and 25 web tests.
- Commit `3dd020d` contains X1.

## V1a · Dictation

Use one official paid-media adapter with fixed OpenAI URLs and catalog-encrypted credentials. Validate short canonical WAV recordings, charge plan quota, and return a draft transcript for review. Keep audio out of SQLite, files, and audit.

- Dictation uses explicitly selected official OpenAI catalog credentials, WAV-only input, a 30-second cap, and short upload and provider deadlines. The transcript returns to the composer without sending. No audio or transcript is saved by the route.
- Offline checks passed with 386 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck and 26 web tests. Provider calls were mocked. Microphone permissions and device recording remain unverified.
- Commit `72f1724` contains V1a.

## V1b · Read aloud

Read only a finalized assistant reply from the caller's own chat. Screen it before provider dispatch, bound the audio response, and cache by owner and exact answer in memory for two minutes.

- Read aloud offers playback per finalized answer, verifies ownership and current plan, screens for credentials, and reserves a daily slot even on cache hits. The memory cache is capped at eight answers and expires after 120 seconds. Audio is never written to disk.
- Offline checks passed with 387 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck, and 27 web tests. Tests used mocked speech and verified replay indices, quota, cross-org access, and cache expiry. Live playback and provider calls remain unverified.
- Commit `d2094d8` contains V1b.

## I1 · Image generation

Let the authenticated chat owner submit an explicit, screened prompt. Use the official paid adapter, apply daily quotas, and pass all provider bytes through the existing offline image parser before writing a generated attachment and its chat event.

- The image request uses a fixed official endpoint and explicit user consent. Prompts are screened before admission. The accepted image is re-encoded through the upload parser, stored with the generated marker and replay event, and downloaded through the normal attachment route. The admin counter shows attempts and the platform's configured cost estimate.
- Offline checks passed with 388 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck, and 28 web tests. The provider and parser were mocked for the new endpoint test. Live provider moderation, billing and image generation were never exercised.
- Commit `811b3ab` contains I1.

## C1 · Approved connectors

Add a platform-admin allowlist, encrypted credentials, per-org grants and daily quotas. Expose only declared tools to an explicitly supplied transport. Changes require an eligible human approval, and connector results take the tool-free follow-up path. Keep production transport disconnected pending its independent egress review.

- Catalog credentials are encrypted and never returned. Per-organization grants and plan quotas restrict the exact tools advertised. Write calls go through the normal human approval callback and recheck the configuration and both roles before dispatch. Subsequent model requests are tool-free, including after reload.
- The transport validates the host, refuses redirects, and pins one validated IP for stateless MCP calls. Streaming-only and session-based MCP servers are unsupported. No live connector transport is registered with chat. That activation remains blocked pending verification of an independent connector egress policy and provider compatibility.
- Offline checks passed with 396 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck, and 28 web tests. Connector traffic and DNS were simulated.
- Commit `032bc00` contains C1.

## R1 · Bounded research

Use fixed search rounds derived only from the user's topic and the existing web quota and transport interface. Save a cited extractive report, stream progress through chat events, and support cancellation. Require an injected verified transport and leave the app's production dependency disconnected.

- Research uses the same daily web quotas, bounded deterministic rounds, and source-only excerpts with numbered citations. Plan settings bound searches, pages, wall time, report size, and runs per day. Progress and results are scoped, and reports use the existing artifact store.
- Tests covered source injection, shared quota, deadlines, cancellation, tenant isolation, and report retrieval. Reports are extractive, with unsupported conclusions omitted. Production returns unavailable because it has no verified web transport.
- Offline checks passed with 400 pytest passes and 13 skips across two invocations, plus the production web build, Bun typecheck, and 29 web tests.
- Commit `5b6e00a` contains R1.

## Security review · Research job recovery

Persist the research job and its start event together. Publish the report reference, completion event, job removal and audit record in the artifact transaction. On restart, close interrupted jobs without replay or transport access.

- Recovery closes jobs once after restart and does not replay their requests. Quota and progress state remain in SQLite. Completion and its audit record are committed in the artifact transaction after rechecking the owner's access and the current plan.
- A synthetic audit failure rolled back the artifact and report event. Restart recovery preserved the counters and verified the audit chain without any transport. Both tests passed in the final inventory.
- Chromium used an in-process fixture with outbound networking blocked. An injected iframe script could not affect the parent, and the sandbox denied cross-origin storage access.

## P1 · Release preparation

Prepare one Cloud release template, a staged restore drill and loopback smoke
check, then add a deployment checklist, public information drafts, and
shared error and focus improvements. Keep the fetch policy separate from
the application host and keep unverified integrations disabled.

- P1a (9087af5) added the Cloud systemd units, local liveness smoke script,
  locked release build, key generation, and private paired backup/restore.
  The existing API health endpoint was reused. Self-review checked that the
  unit passes Cloud mode and secure cookies explicitly, splits service users,
  and places the fetch firewall on a separate host. Linux systemd and a full
  restore on the intended topology remain unverified.
- P1b (b4e3a46) added the owner deploy checklist and manual gates. Timing assumes
  prerequisites are ready. No install, unit start, or smoke command ran on a host.
- P1c (7cb34ac) added public information pages, status and unindexed legal drafts.
  Public prices and automated signup/email verification remain open. The plan
  table lacks approved public prices, and existing auth was left unchanged.
- P1d (353c00f) added shared error recovery, a not-found page and keyboard focus.
  A full per-screen mobile, theme, and accessibility walkthrough remains open.
- P1e adds the ready report and records the review results here.
- Offline checks included 405 pytest passes and 13 skips with the Staff registry
  present. The known Git fixture ran separately under its own confinement
  after failing under nested Seatbelt. The production web build, type check,
  29 Bun tests, shell syntax checks and generated public page checks passed.
  No security test was changed. No restricted files or live credentials were read.
- D1 remains outside these commits. The overnight reviewer noted a possible
  cached analysis image. This pass did not validate D1 on that image.

### Phase 2 handoff

D1 is complete for Staff in `dfdd0f1`. Cloud execution stays disabled pending
runsc verification. The P1 increment adds an announced loading state during
platform-admin access checks. A complete interactive screen pass remains open.
Phase 2 follows K1 through K5 in order. See [Phase 2 notes](PHASE2-NOTES.md).

P1 polish commit `8884116` passed the production web build, Bun typecheck and
30 web tests. The outer offline pytest run passed 422 tests with 19 skips and
hit the existing nested Seatbelt failure in the Git status fixture. That
fixture passed separately under its own confinement, for 423 total passes.

### K1 · Knowledge index foundation

Plan: store encrypted passages and bounded vectors in SQLite with an explicit
organization scope. Test scope, input validation and fencing before wiring a
provider or a chat call.

The index caps each organization at 256 chunks and budgets the complete fenced
model payload by UTF-8 bytes. It has no production entry point. The embeddings
adapter, org-admin source management, per-plan controls, tool isolation, cache,
routing and metrics still need implementation. K2–K5 have threat notes only.

Checks for K1 foundation: 425 pytest passes and 19 skips in the main offline
run, plus the separately passing Git status confinement fixture. The production
web build passed.

## K1 · Official embeddings adapter

Plan and implementation: add a bounded OpenAI embeddings request builder and
validate response indices and vectors before they can reach the knowledge index.
The adapter accepts an injected transport and has no API or chat entry point.
Tests used synthetic vectors and a mock transport. Live provider behavior
remains unverified.

Offline pytest covered 433 passes and 19 skips across two invocations. The
existing Git confinement fixture failed under nested Seatbelt and passed
separately. The production web build passed.

K1 still needs tenant administration, retrieval and cache integration, routing,
and metrics. S2 is queued immediately after K1. Chat web tools remain off.

## K1 · Exact public FAQ cache storage

Plan: isolate cached answers by organization and route, encrypt them, expire
them automatically at lookup, and support organization-scoped purge. Keep
runtime use disabled pending an authenticated approval and public-context
eligibility path.

This change adds and tests the storage primitive. Tests cover cross-tenant
lookup, route separation, disabled and private-context bypass, expiry, purge,
and absence of plaintext in SQLite. No chat, admin, or provider calls use it.

Offline validation covered 434 pytest passes and 19 skips across invocations.
The main run hit the existing nested Seatbelt and Unix socket fixture failures.
Both fixtures passed separately. The production web build, Bun typecheck, and
all 30 Bun tests passed.

D1 remains Staff-only pending Cloud runsc verification. The full P1 interactive
polish pass remains open. K1 still needs tenant administration, chat retrieval,
semantic cache, routing, and metrics. The requested subsequent order is S2,
S3, S4, then K2–K5. No live web or gateway wiring was enabled.

## K1 · Screen and ingest knowledge documents

Plan: screen a complete extracted text document before any provider call, split
it into bounded UTF-8 chunks, and store the encrypted source only after every
embedding batch succeeds. Use an injected mock transport and no API entry point.

Order remains D1 and polish, K1, S2, S3, S5, S6, S4, P2, then K2–K5.
P2 is preparation only. The additional gap-sweep entries in the roadmap are
outside this requested sequence.

The ingestion helper rejects oversized, empty, NUL-containing, and
credential-bearing text before embedding. Tests cover multibyte boundaries,
multiple embedding batches, and a failed batch leaving the index unchanged.
Authorization, plan quotas, audit, and PDF extraction remain responsibilities
of the future ingestion entry point. No live caller uses this helper.

Offline verification with the Staff registry present covered 436 pytest passes
and 19 skips. The Git confinement fixture passed separately because it requires
its own Seatbelt profile. The production web build, Bun typecheck, and 30 web
tests passed. Provider calls were mocked. No SSH, deployment, or web egress ran.

## Gap sweep · owner-approved order

Complete the remaining D1 and polish verification as available, then proceed in
this order:

1. K1 → S2 → S3 → **G1** → S5 → S6 → **G2 → G3** → S4 → P2.
2. **G4 → G5 → G6 → G7 → G8 → G9 → G10 → G11 → G12**.
3. K2 → K3 → K4 → K5.

This supersedes the ordering in the roadmap's gap-sweep introduction. G1 is
the paid-provider safety gate. Plan to test spend reservation and concurrent
admission with fake prices, including the emergency stop, before activating
any paid gateway. For G2, retain the current login protections and test expiry,
replay, and recovery with simulated email delivery. For G3, test chat ownership
on every new operation and ensure edits and regeneration use normal admission.

P2 remains preparation only. Keep safe defaults, org isolation and audit
requirements, mocked providers, and the offline pytest and web build gates for
each commit. Live web egress, Cloud analysis without verified runsc, and Code
Mode 7c stay on hold. This entry changes the schedule only.

## Security review follow-up and P2 survey

Treat the six review findings as the first work, before resuming K1 and the
ordered queue above. The P2 survey is owner-provided. Nothing was probed or
deployed from this checkout.

P2 is preparation only. The target is the live Ubuntu 24.04 Toshost host,
with roughly 730 MB available RAM, seven existing Docker containers, Python
3.12, Node 18, and no host uv. Build the static Next export off-host. Package
the API and dedicated fetch worker in Python 3.13 containers with explicit CPU
and memory limits. The API ceiling is 1 GiB, subject to a lower combined budget
that preserves headroom for existing services. Publish the API only on loopback
port 8090 and keep the fetch worker on its isolated socket. Do not require a
project sandbox, gVisor, host Node/Python upgrades, or port 3090 for a static UI.
The fetch worker and chat web egress stay disabled pending verification.

Place only the tai.tos.llc vhost in /etc/nginx/conf.d, using the host's existing
HTTP-01 /var/www/acme pattern. Require a DNS and certificate preflight, an exact
Host check because unknown hosts can return 200, timestamped conf.d backup,
nginx -t before reload and rollback, and a toshost.com 200 baseline/postcheck
that the operator runs only during the authorized rollout. Disable SSE
buffering and use a long read timeout. Never modify the live Toshost vhost.

The defect sequence passed full offline pytest before each commit
(442, 443, 445, 446, 447, and 449 passes, all with 19 skips). The production
web build passed at every gate. The Python test harness blocked external DNS
and connections without nesting the Git fixture's Seatbelt profile. The six
fixes cover private web context, connector grant credentials and schemas,
proxy and login limits, public-share rate limiting, split backups with the API
lock, and Cloud unit hardening. systemd enforcement and restore in an Ubuntu
staging environment remain unverified. Live web transport remains disabled.

### K1 resumed after the security fixes

Added default-off plan administration and a signed-in organization admin view
to list and delete encrypted knowledge sources. The route exposes only source
IDs and chunk counts. A plan downgrade still permits deletion. Tests cover
two organizations, platform/legacy privilege boundaries, the write-header
requirement, and org-scoped audit records. No embeddings or provider
transport is enabled by this sub-step. Source ingestion UI, retrieval, paid
model bypass, routing, and metrics remain open. S2 and later queue items have
not started.

### K1 · Organization-admin text ingestion

Plan: bound the request body, screen text before embeddings, and commit the
encrypted source with its audit record after rechecking plan access. Test
with an injected transport. Keep live embeddings disconnected.

The text endpoint limits body reads to 128 KiB and 15 seconds and allows two
concurrent ingestion requests per process. The existing organization index
cap still applies. The regression test covers plan gating, missing backend,
write headers, oversized input, credential screening, encrypted source
registration, cross-org deletion refusal, and body-free audit records.
Live ingestion needs provider admission and a configured embeddings transport.
PDF ingestion, the UI, chat retrieval, answer-cache integration, and metrics
remain open. S2 stays queued after K1.

The K1 text-ingestion commit passed the full offline suite with the Staff
registry present (451 passed, 19 skipped), plus the production web build,
Bun typecheck, and 30 web tests. Providers were mocked. No external networking,
SSH, or deployment ran.

### K1 · Answer cache purge

Plan: let organization admins purge their own approved FAQ cache after a plan
downgrade. Keep the action audited and test that another organization's cache
survives.

The organization-admin endpoint deletes only its own cached answers and
commits a count-only audit entry in the same transaction. Tests cover a
second org with the same FAQ, the write-header check, platform-only identity
refusal, and availability without an assigned plan. The full offline suite
passed with the Staff registry present (452 passed, 19 skipped), and the
production web build passed. No live calls ran. This endpoint has no UI yet.

### K1 · Knowledge upload and management

Plan: expose UTF-8 text and screened PDF uploads to organization admins. Reuse
the attachment PDF sandbox and keep the existing request and extracted-text
caps. Show the existing cache purge action alongside source management.

The Brain panel accepts text, Markdown, and PDF and can purge cached answers.
Only screened extracted PDF text reaches embeddings. Tests used a simulated PDF
sandbox and embeddings provider. Full offline pytest passed with the Staff
registry present (453 passed, 19 skipped). The production web build passed.

### K1 · FAQ cache and guarded retrieval

Plan: let an org admin publish a screened exact FAQ for an allowed route. On a
fresh tool-free turn, check the scoped cache first, then consult a bounded
tenant index if a transport is supplied. Keep knowledge-derived replies under
the same persistent tool isolation used for web replies. Report monthly usage.

The chat path checks approved exact FAQs and uses a fenced, token-budgeted
knowledge prompt on a fresh tool-free turn. It records scoped monthly metrics.
A matched FAQ bypasses the model. A retrieved passage disables web and other
tools and keeps subsequent turns isolated through reload and compaction.
Embeddings remain unavailable in production pending admitted provider egress.
Semantic answer reuse is deferred because high similarity alone does not
establish that the approved answer fits a different question.

Full offline pytest passed (455 passed, 19 skipped). The production web build
passed. A staged-file overlap put the initial FAQ route and web types in the
preceding upload commit before their companion changes. This commit adds those
companions and verifies the combined behavior.

The tested Brain runtime and regression tests are included in `56068d2`.
They were omitted from `4b69c09` when committing the explicit file list.

### S2 · Gemini search grounding

Plan: add the official grounding endpoint to the existing search-provider
interface. Preserve shared quota, fencing and audit. Keep Brave as default.

The platform admin can save a Gemini key and choose Gemini-first with Brave
fallback. Gemini requests use a fixed official endpoint and google_search.
The provider chain has per-provider circuits and returns a plain quota-limit
message when fallback cannot answer. Tests used injected transports.
Full offline pytest passed (457 passed, 19 skipped), as did the web build.
Live chat transport and intended-host egress remain disabled.

### S3 · Provider key pools

Plan: make credential pools an explicit platform-admin action and keep each
key's circuit separate. Preserve route approval and provider concurrency rules.

Platform admins can add, rotate, disable, delete, and test encrypted keys.
The browser gets labels, last four characters, and scoped monthly metadata.
Managed fallback can move from a rate-limited key to another key. Empty
or disabled pools stay closed and never reactivate the old credential.
Full offline pytest passed (458 passed, 19 skipped) and the web build passed.
OmniRoute and wcode activation remain blocked on independent gateway egress
and approved-upstream evidence. No gateways or model discovery were enabled.

### G1 · Spend admission and paid-provider pause

Plan: reserve worst-case priced usage before dispatch, serialize the two
caps, and expose the controls only to platform admins. Keep local models
available when paid providers are paused.

Managed model attempts now reserve against monthly organization and UTC daily
account caps. Known actual usage settles the reservation. Failed, interrupted
or unknown attempts keep their reserved charge. The admin page reports current
reservations and an 80 percent monthly warning. The paid pause also covers
legacy paid chat and official media. Unpriced media is refused under a
configured spend cap. Tests used synthetic prices and mocked providers.
Full offline pytest passed (460 passed, 19 skipped) and the web build passed.
Historical pre-ledger spend, spend-spike email, and broader abuse throttles
remain open. Existing chat concurrency and route quotas stayed in force.

### S5 · Display models and power tiers

Plan: map opaque choices to managed routes on the server. Filter them by plan
and Code mode, enforce quota with chat admission, and emit display names only.

The default-off catalog supports named tiers, Latest with Auto, fixed Auto,
an Auto-only plan, tier quotas, and successor lookup. Chat preserves the
selected choice when reloaded. Attachment fallback stays inside the tier's
route. The turn applies bounds for output tokens, context, time, steps and
optional reasoning effort. New display-catalog answers show the display label
rather than dispatch metadata. Existing stored legacy replies are unchanged.
Full offline pytest passed (461 passed, 19 skipped) and the web build passed.

### S6 · Live step trail and Stop

Plan: persist fixed-label progress events and scope cancellation to the owner
and active chat. Reuse SSE replay and heartbeats. Record timing without prompt
or tool arguments.

Opt-in plans show running and completed steps. Stop cancels the active turn,
releases its busy state, and records the action. The latency endpoint reports
first-token and total-time p50 and p95 to platform admins. Regression tests
checked cancellation, cross-org denial, the write header, and event replay.
Full offline pytest passed (462 passed, 19 skipped), and the web build passed.
Live provider cancellation, the 300 ms browser target, general hedging, and
connection pooling remain unverified or deferred. No duplicate requests run.

### G2 · Account security

Plan: keep the existing password and session controls, bind MFA enrollment to
the current authenticated browser session and password, and exercise recovery
without mail delivery to a real address.

Opt-in enrollment supports TOTP and hashed one-time recovery codes. The
browser login accepts a second factor and preserves generic failures and
lockouts. Users can inspect active sessions and recent sign-ins and revoke
other sessions. Password recovery requires an injected sender, stores only a
digest of the code, and revokes sessions on completion. The tests used a fake
sender and verified MFA replay refusal and cross-account isolation.
Full offline pytest passed (464 passed, 19 skipped) and the web build passed.
Live reset email, email verification, change-email UX, and native OTP entry
remain open. Enabling the privileged MFA requirement before enrollment can
block administrators. Leave it off until every affected account is enrolled.

### G3 · Chat library

Plan: provide owner-scoped search and metadata edits, bounded transcript export,
and vote storage without copying attachments or revealing tool records.

The default-off library supports rename, pin, archive, restore, move, delete,
search, Markdown and JSON export, and reply feedback. Tests verified that
another organization cannot access or modify a chat through the new routes.
Exports omit tool output. Full offline pytest passed (465 passed, 19 skipped)
and the web build passed. Edit/regenerate, branching, PDF export, title
generation and administrative feedback review remain open.

### S4 · Versioned answer style

Plan: append presentation guidance below the current safety prompt, keep
editing on the existing proposal workflow, and normalize provider preambles
before streaming or saving the answer.

The default-off style layer supports approved organization tones. It removes
leading reasoning wrappers and boilerplate across stream chunks and caps
visible text. Markdown code blocks show the language and offer a copy button.
The rubric and 32 mocked fixtures cover formatting and verification language.
Full offline pytest passed (499 passed, 19 skipped). The production web build
passed after fixing the optional children type on the code block renderer.
Real answer quality, layout stability, and model comparisons remain unverified.

### P2 · tai.tos.llc preparation

Plan: build the API and static UI off-host, bind the resource-capped container
to loopback, isolate its nginx host configuration, and keep fetch disconnected.

The kit includes an amd64-by-default Python 3.13 image build, static export,
dedicated systemd API unit and bridge, TLS vhost, pre/post smoke checks,
timestamped config backup, and scoped rollback. The fetch fixture has no
network and is not installed by the kit. No install, rollback, image build,
target probes, SSH, or deployment ran. Offline shell syntax and boundary
tests passed, with 501 pytest passes and 19 skips. Both web build modes passed.
Target portability, Docker host isolation, memory headroom, certbot, and a
restore drill remain unverified.

### G4 · Prompt library

Plan: scope personal and organization prompts, enforce quotas, and insert
templates into drafts without triggering a turn.

The default-off library supports saved prompts, admin-authored organization
templates and starters, safe variable expansion, and composer slash commands.
Prompt text is screened and encrypted. Tests cover tenant and owner scope,
quota, secret refusal, and draft expansion. Full offline pytest passed
(502 passed, 19 skipped), along with the production web build and Bun fixture.
Skill-specific starter selection is waiting on K2.

### G5 · English and Bangla preferences

Plan: use an account-scoped language choice and fixed answer-language
instructions. Start with the main navigation, settings and composer.

The default-off setting persists English or Bangla UI and answer language per
account. Primary labels, activity dates and number formatting use the catalog.
The model receives a fixed language preference after its safety instructions.
The offline Python suite passed (503 passed, 19 skipped), the web build passed,
and the Bangla formatting fixture passed with an explicit Bengali digit
fallback for runtimes that lack this locale. Remaining screens require
translation and mobile review.

### G6 · Chat export and inactivity retention

Plan: export only the owner's chat data, allow org-admin retention policy
with an explicit duration, and skip active turns during cleanup.

The owner can download a bounded transcript export. The default-off retention
setting offers 30, 90, 365 days or indefinite storage. Older records begin
aging when first observed. The hourly cleanup deletes idle scoped chat state
through the same database deletion path and records an audit entry. Tests
verified cross-org export isolation and that a busy chat survives cleanup.
Full offline pytest passed (504 passed, 19 skipped) and the web build passed.
Account deletion, complete account exports, and backup rotation enforcement
remain open.

### G7 · Request observability

Plan: add payload-free request correlation, generic health probes, and
platform-admin metrics without changing stream delivery.

Responses include a generated request ID. Optional structured logs record
only the route template, status and elapsed time. Public liveness and
readiness return generic status. Platform admins can see disk capacity,
provider circuits, sandbox configuration, and opted-in latency percentiles.
Full offline pytest passed (505 passed, 19 skipped) and the web build passed.
Backup age, external error tracking, and the real monitoring target remain open.

### G8 · Release checks

Plan: add CI, version reporting and a path-based secret guard. Verify a built
dashboard with an offline browser and simulated API.

CI runs pytest, build, typecheck and web tests. A manual job prepares
dependency audits. The local Playwright test intercepted every request and
verified sign-in, model choice, and persisted progress/display output. The
release exposes its semantic version and has a changelog. Full offline pytest
passed (506 passed, 20 skipped), the separate browser test passed, and both
normal and static web builds passed. Hosted CI, audits, full browser coverage,
load testing, and a replacement migration framework remain open.

### G9 · Client API keys

Plan: issue hashed organization keys only when a plan and both monetary caps
are configured. Restrict completion input to bounded chat text and approved
routes. Do not register tools or disclose real model IDs.

The default-off API supports revocable keys, capped completions, SSE and usage
counts. It rejects tool declarations, cross-org revocation, and forbidden
routes. Tests used mocked completions and verified credential redaction,
limits, streaming and revocation. Full offline pytest passed (507 passed,
20 skipped) and the production web build passed. Outgoing webhooks and live
SDK compatibility remain open.

### G10 · Support and trust

Plan: let opted-in users send a support category and request reference. Ask
explicitly before including text. Keep help and legal drafts available.

Support records are org scoped and audited, with screened notes encrypted.
Platform reviewers see metadata and must open a note explicitly. Providers
and processing disclosures appear on a draft trust page, alongside help and
release notes. Full offline pytest passed (508 passed, 20 skipped) and the web
build passed. Support queue delivery and owner approval of public policy text
remain open.

### G11 · Optional installable web app

Plan: keep the service worker disabled until a user opts in and cache only
a public reconnect page. Avoid all API and private route caching.

Eligible plans expose installation and mobile composer spacing. The worker
stores a single public shell with credentials omitted and rejects redirects
for the cached resource. It leaves API, admin, share and chat URLs alone.
Full offline pytest passed (509 passed, 20 skipped), along with the web build
and the web cache-policy test. Browser installation and mobile keyboard
behavior remain unverified on physical devices.

### G12 · Content safety operations

Plan: allow platform admins to suspend individual client orgs. Preserve
audit and block login, existing sessions, ongoing chat and research turns,
and new scheduled or public-share use. Leave moderation provider calls off.

Suspension revokes sessions and stops new authenticated access. The optional
moderation path checks bounded latest text, refuses probable credentials,
fails closed without a configured backend, and audits decisions without input
text. The public policy and legal handling notes remain drafts. Full offline
pytest passed (511 passed, 20 skipped) and the web build passed. Provider
moderation, handling by humans and legal approval remain unverified.

### K2 · Reviewed SKILL.md packages

Plan: safely import bounded zip packages, pin and inspect an immutable
version, and isolate any answer that uses skill instructions from tool calls.

Org admins can upload and compare versions, inspect instructions, and
approve or withdraw an exact digest. Models see metadata and can load a
reviewed body from a fresh tool-isolated turn. Both loading and the final
answer enforce org and plan checks. Scripts stay as inert encrypted files.
Full offline pytest passed (512 passed, 20 skipped) and the web build passed.
Tests covered archive escapes, symlinks, protected paths, size, tenant
isolation, digest corruption, and attempted injected command dispatch.
Script execution, personal skill import, and archive-provider compatibility
remain open.

### K3 · Curated plugin bundles

Plan: publish metadata that references approved connectors and immutable
skills. Reject embedded URLs, credentials and executable definitions.

Platform admins can publish and see enablement counts. Org admins can
activate within plan limits only after referenced grants and pinned skills
are approved in their organization. Activation adds no tools or write
authority. Full offline pytest passed (513 passed, 20 skipped) and the web
build passed. Live connector use and import of OpenAPI or MCP definitions
remain gated on connector review and egress.

### K4 · Desktop pairing and local workspace guard

Plan: use a separate, disabled-by-default Cloud pairing protocol, then test
the local guard without a remote command or file channel.

Client accounts can generate short-lived one-time pairing codes under a plan
limit, see their devices and revoke them. The platform Stop control invalidates
pending codes and devices. Credentials are hashed. The manual CLI reads only a
specific guarded local workspace, with protected paths, browser profiles,
symlinks, hard links and replaced roots refused. Full offline pytest passed
(515 passed, 20 skipped) and the web build passed. Remote edits and commands,
native distribution/signatures, and cross-platform sandbox validation remain
blocked or unimplemented. No workstation agents were installed.

### K5 · Local Chrome/Edge permission prototype

Plan: start with local tab consent, fixed scrolling and Stop. Keep model
transport, typing, navigation and site side effects entirely disabled.

The unpacked MV3 extension has no broad site or persistent host permission.
A user grants a single public HTTPS tab, then confirms each bounded scroll.
A banner and browser badge show control. Stop, navigation and tab closure
invalidate the grant, and the unit test proves a queued scroll fails before
reaching Chrome scripting after Stop. Full offline pytest passed (517 passed,
20 skipped), including the Node policy tests, and the web build passed.
Production pairing, plan integration, distribution, full site behavior and
desktop computer use remain open. No extension was installed.

### Final security self-review

Rechecked pooled credentials and client spend caps at dispatch. Revoked
credentials in an older route candidate are rejected before a provider call.
Client API calls still require both monetary caps when reserving budget.
The paid-provider pause also reaches the isolated embeddings, Brave and
Gemini adapters. Public chat events mask legacy backend IDs, provider errors
stay generic, and suspension clears chats canceled before startup. Requiring
privileged MFA now blocks older unenrolled sessions and legacy bearer access.
The P2 build checks committed release paths before archiving, and the install
script fails if available memory cannot be verified.

The final offline suite passed **524 tests with 20 skips**. The ordinary web
build, static export, Bun typecheck, and all **33 web tests** passed. One
separate Chromium E2E passed with every request intercepted. The P2 nginx
template passed a local syntax test using a synthetic certificate. The final
self-review commit contains the tested code and this report.
