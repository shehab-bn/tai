# Phase 2 design and threat notes

## K1 · TosAI Brain

Start with an organization-scoped encrypted knowledge store and bounded cosine
retrieval. Persist only source IDs, metadata needed for ordering, embeddings and
ciphertext. Validate vector shape and reject nonfinite inputs. The org ID must
come from authenticated server context when the store is wired into a route.

Only organization admins may manage sources and approve reusable answers.
Treat retrieved passages as untrusted data and disable tools when they reach a
model, including through summaries or subsequent turns. Use a plan budget for
the complete fenced payload. Refuse cache lookup and insertion for chats that
have attachments, private instructions or memory, tools, projects, or server
context. Keep approvals scoped to the exact reusable answer and expire entries.
Model routing, provider calls, plan UI and audit must be tested before exposing
the feature. The first storage increment exposes no API or model tool.

The OpenAI embeddings adapter uses the fixed official endpoint and model
with an injected transport. Validate request sizes and response indices and
vectors before storing anything. Provider errors are replaced with a generic
message to avoid exposing document text or credentials. Keep the adapter
disconnected until callers enforce org scope and plan entitlement.

The knowledge management API derives the organization from an authenticated
org admin. It lists source IDs and chunk counts and allows removal after a plan
downgrade. Plan controls default to off. Ingestion remains disconnected until
an approved embeddings transport and credential are configured. Audit only
source IDs and counts. Chat retains its existing private-context restrictions.

## S2 · Gemini search grounding after K1

Use the official Gemini API behind the existing search provider interface.
Keep the same quota and untrusted-content boundary for both providers. Chat
transport stays disconnected pending fetch-host egress verification.

## K2 · Skills

Treat imports as data until a tenant admin approves a specific immutable hash.
Show name and description only during selection. A loaded instruction body
cannot add tools, change approvals, or override protected paths. Validate
archive paths, types, file counts, and expanded sizes before saving. Run
approved scripts only through the existing networkless sandbox. Refuse script
execution for user-created skills without that approval.

## K3 · Plugins

Interpret manifests as catalog metadata, with no install hooks or UI code.
Resolve skill versions and connector IDs against approved catalogs and derive
tenant scope from auth. Connector URLs from an import remain inert until they
pass C1 review. Preserve per-tool permissions and fresh approval for writes.
Keep transport disconnected pending the connector egress checks.

## K4 · Desktop companion

Use a separate outbound-only pairing and execution protocol with a short-lived
single-use pairing code, hashed device tokens, and a revocation check at
dispatch. Bind every approval to the exact device, workspace, action, and
payload. Check protected paths and symlinks locally before each operation.
Refuse commands without a verified sandbox. Expose a local Stop control and
refuse credential fields, payment fields, sends, and purchases in this client.
Keep distribution disabled until signing and update verification are exercised.

## K5 · Browser extension

Grant access to a single active tab and origin by explicit client action.
Invalidate consent on navigation, tab replacement, or Stop. Treat DOM text and
screenshots as untrusted. Execute only a single current, approved action and
check the destination and field again immediately before dispatch. Refuse
password, payment and identity fields, downloads, private destinations, and
silent acceptance of terms or cookies. Require fresh explicit approval for
sends, purchases, transfers and deletes. Stop clears queued actions and
permission state. Desktop control remains experimental and disabled.

#### K1 exact answer cache

Cache entries will be explicitly approved public FAQ answers, indexed by an
organization-scoped keyed digest of the exact question and route. Encrypt the
answer, require expiration, and allow an org-wide purge. Private-context turns
must bypass lookup. Keep this storage primitive disconnected from chat until
the caller can authenticate the approval and establish eligibility from the
actual turn context. Semantic matching requires its own isolation review.

## S3 · Managed provider credentials

Keep the existing single-key route until a platform administrator opts a
provider into its key pool. Then skip the legacy key, including after
deleting or disabling every pooled key. Audit mutations using labels and
never include credential material. Keep gateway activation pending a pinned
transport and independently verified upstream policy. A gateway name alone
cannot establish that it uses approved paid backends.

## G1 · Paid-provider admission

Reserve the priced upper bound before each paid model attempt in a SQLite
write transaction. Count pending and uncertain requests against both limits.
Use reported usage to settle completed attempts. Apply the global pause at
adapter boundaries and refuse unpriced calls for organizations with caps.
Keep local model calls independent of the paid-provider pause.

## S5 · Display models and tiers

A display tier references an existing managed route. Resolve capabilities and
plan membership on the server. A fallback cannot get outside that route.
Keep the catalog opt-in. Test that public catalog metadata carries only
opaque choice IDs, labels, descriptions, and capability flags.

## S6 · Live progress and Stop

Keep progress payloads to fixed labels, state and elapsed times. Test
a canceled in-flight model call, ownership checks, and cursor replay.
Report first-token and total time for opt-in turns. Preserve the current
SSE reauthorization and keepalive behavior. Leave duplicate paid hedges
disabled while cancellation and spend accounting are being established.

## G2 · Account security

Keep password, lockout and session hashing semantics. Bind enrollment to the
owner's current web session and password, seal TOTP seeds with a dedicated
key, and consume OTP time steps and recovery codes transactionally. Native
sign-in must refuse accounts with MFA unless a factor is supplied. Require
operator opt-in before enforcing MFA for already provisioned administrators.

## G3 · Chat library

Use authenticated org and chat ownership for metadata, search, export and
feedback. Export bounded user and assistant text as a download. Keep tool
payloads, approval records, attachments and hidden context out of the export.
Block project moves while a turn is active and check ownership of the
destination project in the same transaction.

## S4 · Answer style and quality evaluation

Add a versioned presentation layer after the existing safety instructions.
Use controlled org tone choices. Use an incremental normalizer for leading
provider preambles and hidden reasoning tags across chunk boundaries. Keep
existing edit proposals, approvals, and tool policy as the only way to change
files. Evaluate fixed chat, Code, safety, and ambiguity fixtures offline.

## P2 · Toshost release preparation

An immutable API image and static web files are built off-host. The target
uses a dedicated bridge and loopback port. Probe the existing vhost before
and after activation, back up conf.d, and roll back only TosAI-owned files.
A fetch worker template is included with networking off and no installed
socket. Do not enable it until the upstream policy and verification pass.

## G4 · Prompt library

Store organization templates and private saved prompts separately within each
authenticated organization. Screen prompt text and encrypt it at rest. Reuse
the composer as the only send entry point. Templates and slash shortcuts
populate drafts and cannot trigger a model or tool themselves.

## G5 · Language preferences

Store language choices by authenticated account. Use a fixed Bangla and English
catalog with locale-aware formatting. Add only a fixed answer-language
instruction to the current model prompt. Keep tools and approvals unchanged.

## G6 · Data rights and retention

Export bounded, owner-scoped chat data and attachment metadata using the same
session identity as the dashboard. Keep tenant retention off unless an
organization admin selects a period on an eligible plan. Start aging older
chats conservatively at first observation. Purge only idle chats and preserve
content-free audit records. Verify cascading deletion on synthetic state.

## G7 · Request observability

Assign a request ID at ingress and log only bounded route templates,
status and elapsed time. Keep liveness and readiness responses generic.
Restrict detailed metrics to platform admins and avoid prompt, path,
credential, IP, and raw exception fields.

## G9 · Client API and webhooks

Issue hashed chat-only keys to organization admins with revocation and
scoped usage. Require defined spend caps before paid API admission. Resolve
only plan-allowed routes or display tiers. Never attach a tool schema.
Keep outgoing webhooks disconnected pending independent destination controls.

## G8 · Release checks

Add a CI gate with read-only repository permission and no production
credentials. Playwright serves a built static export and mocked API responses.
Keep new migration work out of this increment. Exercise the existing
versioned upgrade with synthetic earlier data and document the rollback limits.

## G10 · Support and trust

Store support report references with the authenticated org and user. Attach
a validated request ID. Store no chat, prompt, or attachment automatically.
Let the sender explicitly include screened text and give platform admins a
limited review view. Keep legal and subprocessor text marked draft.

## G11 · Optional PWA shell

Register only after a signed-in user opts in on an eligible plan. Cache
one immutable static offline page, with credentials omitted. Never cache API,
chat, upload, generated files, private navigation responses, or user content.

#### K2 implementation scope

Bound ZIP uploads and parse Claude/OpenAI-style SKILL.md frontmatter as data.
Store each immutable package under its digest. Require organization review
before selection, and offer skill loading only in a tool-isolated turn.
Preserve package scripts and resources as inert files pending a verified
approved sandbox execution path.

## G12 · Content safety operations

Apply suspensions to authenticated access, existing sessions, and new API
credentials. Preserve historical audit records. Keep moderation default off,
send only the latest text to an injected adapter, and record decisions without
content. Leave abuse reports inside the existing audited support queue.

#### K3 implementation scope

Accept only metadata and immutable skill or approved connector references.
Reject URLs and embedded callable definitions before storage. Activation must
recheck per-organization skill approvals and connector grants. Plugin
activation cannot grant tools, send credentials, or bypass write approvals.

#### K4 implementation scope

Start with a separate Cloud pairing namespace and no file or command
dispatcher. Issue high-entropy, expiring single-use codes. Hash device
credentials, check the current user and org at every request, and expose
revocation and a platform kill switch. Keep distribution and execution off
pending signed native packaging and a verified local sandbox.

#### K5 implementation scope

Use MV3 activeTab permission and an explicit grant bound to the current
tab and origin. The local prototype accepts only bounded scrolling after a
separate confirmation and has a global Stop command. Leave typing, clicks,
navigation, downloads, sends and purchases disabled. No page data, model
transport or signing channel is connected until the wider controls can be
verified.
