# TosAI — notes for coding agents (Codex, Claude, etc.)

TosAI is an ops agent for Toshost servers. You chat with it, it uses MCP tools
(SSH diagnostics, browser, media), and anything that changes a server needs a
human to approve it first.

## Layout

- `src/tosai/core/` — the security layer. `policy.py` (command allowlist / deny
  rules from `config/policy.yaml`), `risk.py` (READ / CHANGE / DESTRUCTIVE /
  DENIED), `approval.py` (HMAC approval tokens, single use, 5 min), `guard.py`
  (`gate()` every MCP server calls before acting), `audit.py` (hash-chained
  `data/audit.jsonl`), `users.py` (email/password users, sessions, lockout),
  `registry.py` (reads `../.localhost-dashboard/servers.json` = the REAL
  production server list), `settings.py`.
- `src/tosai/servers/` — FastMCP servers: `infra.py` (SSH via the Mac's ssh-agent),
  `browser.py` (Playwright / CDP), `media.py` (ComfyUI + ffmpeg).
- `src/tosai/orchestrator/` — `agent.py` (tool loop, approvals, sessions),
  `router.py` (LiteLLM with fallback, compaction), `api.py` (FastAPI, port 8090),
  `cli.py` (`tosai chat | serve | user ... | audit ... | check | servers`).
- `config/models.yaml` — model profiles. Default is local Ollama `tos-pro-max`.
- `web/` — Next.js 16 dashboard (port 3090), Claude-style chat UI, proxies
  `/api/*` to 8090. Components in `web/components/`, styles in `web/app/globals.css`.
- `tests/` — pytest; `conftest.py` isolates data dir and uses a fake dead server.

## Run / test

```bash
uv run pytest -q                 # must stay green (39 tests at handoff)
uv run tosai serve --port 8090   # API
cd web && npm run dev            # UI on http://localhost:3090
cd web && npm run build          # must build clean
uv run tosai user add EMAIL --role admin --name "Name"   # user types the password
```

## Hard rules — do not break these

1. Never weaken `core/policy.py`, `core/guard.py`, `core/approval.py`,
   `config/policy.yaml` deny rules, or the role caps (viewer < operator < admin)
   to make something "work". Add a test instead.
2. Every tool that changes a server must go through `guard.gate()` and need a
   valid approval token. The model must never see or fill the `approval` param.
3. Do not run CHANGE or DESTRUCTIVE commands against real servers in tests.
   Tests use the fake server from `conftest.py`. Read-only checks (uptime, df)
   on a real server are OK only when the user asks.
4. Do not read, print or copy secrets: `.env`, `data/approval.key`,
   `data/tosai.db`, `~/.dsh/`, ssh keys. Do not choose passwords for the user.
5. Do not add any Antigravity / Google-Gemini-via-OmniRoute model to
   `config/models.yaml` (account was banned for that use).
6. Auth: keep scrypt hashing, hashed session ids, HttpOnly SameSite=Strict
   cookie `tosai_sid`, the `X-TosAI: 1` header check on writes, lockout and
   IP throttle. Add tests for any auth change (`tests/test_users.py`).
7. Use our own TosAI mark in the UI, not Anthropic/Claude logos or names.
8. Commit in small steps with clear messages; never commit `.env` or
   anything in `data/`.
9. Client data is separated by `org_id`. Never return or act on another org's
   data; every new endpoint needs an isolation test.
10. AI for clients only through official paid APIs (OpenAI / Anthropic /
   Gemini API keys, OpenRouter, our own Ollama/vLLM). Never wire a personal
   ChatGPT / Codex / Claude / Gemini subscription login behind the service.
11. Provider API keys and per-org SSH keys are encrypted at rest and never
   returned by the API after saving.
12. Client orgs never reach Toshost's own servers, the Mac ssh-agent or
   `.localhost-dashboard/servers.json`.

## Current plan: TosAI as a client service

**Read `docs/SERVICE-PLAN.md` before starting work.** TosAI is now a service
for Toshost clients with an admin panel for AI providers, fallback routes,
plans and clients. Work through its "Build order" table one phase at a time:
plan, build, test, commit, then stop and show the owner.

Done before the plan change (items 1-8 of the old list): git baseline, SQLite
chats/approvals, SSE streaming, user admin page, tool limits, compaction test,
audit filters/export, HTTPS deploy template (not deployed). Mac app started
in `apps/mac/` (local mode).
