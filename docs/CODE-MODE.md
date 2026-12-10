# Code mode: Claude Code-style projects in TosAI (plan, 2026-12-09)

Owner request: a coding experience like Claude Code / ChatGPT Codex. Pick a
project folder, let TosAI read, edit and run code there, and keep the work
saved in that folder. Model picker always visible.

## What the user sees

- **Sidebar → Projects**: list of projects, with each project's chats under it.
  *New project* → pick a folder (see "Folder picking"). Chats with no project
  stay in Recents as today.
- **Chat header** in a project: project name, folder path, git branch, and a
  "Files" toggle.
- **Composer**: model picker (all chats, can switch mid-chat; next reply uses
  the new model), mode switch **Chat / Code**, and permission mode:
  - *Ask before edits* (default): every file change shows as a diff card with
    Accept / Reject.
  - *Auto-accept edits*: edits apply right away, still shown as diffs, and can
    be undone.
  - Commands always follow the policy (see Safety).
- **Right panel (toggle)**: file tree of the project, file viewer, and a
  "Changes" tab with all diffs from this chat; *Undo this change* per file and
  *Undo all from this chat*.
- Tool steps in the reply show friendly labels: "Read `src/app.ts`",
  "Edited `api.py` (+12 −3)", "Ran `npm test` (passed)".

## Tools the model gets in Code mode (new MCP server `servers/code.py`)

`list_dir`, `read_file` (line ranges, size cap), `search` (ripgrep, respects
.gitignore), `edit_file` (exact old→new replace, must match once, returns a
diff), `write_file` (new files), `delete_file` (approval), `run_command`
(cwd = project, timeout + output cap), `git_status`, `git_diff`,
`git_commit` (approval; never `push` without approval; never force-push).

## Folder picking and where code is saved

1. **Staff / local mode (TosAI running on your Mac)**: code stays in the real
   folder on disk, like Claude Code. The admin sets *allowed project roots*
   (e.g. `~/Sites`). The web UI shows a folder browser limited to those
   roots. The Mac app uses the native macOS folder picker and passes the path,
   still checked against the allowed roots.
2. **Cloud clients**: a browser can't hand a real folder to a server, so the
   project is a server-side workspace (already built: zip upload, download).
   **Repository import** downloads a branch archive using the client's
   optional read-only token and imports it into the workspace. Push is a
   separate design step. Later, **TosAI Connect** (Mac app / CLI) links a local folder
   on the client's own computer to Cloud TosAI over an outbound connection, so
   their code stays local.

## Safety (must have tests)

- Every path is resolved with realpath and must stay inside the project root:
  no `..`, no symlink escape, no absolute paths outside.
- Secret files are never read or sent to the model by default: `.env*`,
  `*.pem`, `*.key`, `id_*`, `.ssh/`, `.aws/`, `credentials*`, `data/` of TosAI
  itself. The project owner can explicitly allow a file.
- `run_command` routes `ls` and `cat` through the guarded file tools. Tests
  and builds execute project code. Exact allowlisted checks run against a
  disposable project snapshot on the configured Docker runner, with no
  network, a clean environment, a disposable home, and resource limits.
  A configured sandbox is required. Staff host execution is disabled pending
  whole-process-tree cleanup and aggregate resource limits.
- Staff Git status on macOS reports tracked path names only and suppresses
  protected rename pairs. It recognizes exact staged renames. Use the chat’s Changes history for edit details. Git patches,
  commit and push remain unavailable.
- Every edit is backed up before writing (per chat), so Undo always works even
  outside git.
- Audit: every read, edit, command and commit is logged with project + chat.
- Cloud mode: Code mode runs only in the sandboxed workspace (gVisor), never
  on the host filesystem.
- Prompt injection: file contents and command output are data, never
  instructions (system prompt + no auto-approval because a file says so).

## Model picker

- Show the picker in **every** chat, not only new ones; changing it applies
  to the next reply and is shown as a small "Switched to X" note.
- Staff see staff profiles + managed routes; clients see their plan's routes.
- Add a **Code** route (code-strong models first, local coder last) and make it
  the default when the chat is in Code mode.

## Build order

1. Model picker in all chats + Code route default.
2. Projects (DB: project, root path, owner org/user), sidebar, chat ↔ project.
3. `servers/code.py` tools with path/secret guards + tests.
4. Diff cards (Accept/Reject), permission modes, Undo/backups.
5. Right panel: file tree, viewer, Changes tab.
6. `run_command` + git tools with policy + approvals.
7. Mac app native folder picker; Cloud Git connect; later TosAI Connect.

## Staff dependency images

From a Staff terminal, run `tosai sandbox deps PROJECT` with a project ID or
unique project name. Review the listed root manifests and lockfiles and the
install commands before confirming. The installer runs on the dedicated
Docker daemon, with network access, without host mounts or forwarded
credentials. Configure that daemon on a runner with no route to Toshost
networks. Cloud and chat cannot start these installs.

The JavaScript installer requires exactly one lockfile and skips lifecycle
scripts. Python uses locked third-party dependencies or binary wheels from
`requirements.txt` or a single requirements variant. The pinned base image must supply the selected package
manager. Checks use the resulting local image ID, read-only dependencies,
and a disposable project snapshot with networking disabled. Rerun the
terminal command after manifest, lockfile, or base-image changes.

## Sandbox setup

Run `tosai sandbox setup` on the dedicated Docker runner host. It checks the
configured socket or the default Colima and Docker sockets. Pass
`--socket /absolute/path/docker.sock` to select another local daemon.
Building can fetch base images and package-manager packages. The command
prints settings for the resulting immutable local image ID. Add them to the
TosAI service environment and restart TosAI. The same daemon must retain the
image for use by the API. Cloud still requires gVisor.

## Cloud repository import

Cloud workspace owners can import a branch as an archive from GitHub, GitLab,
or Bitbucket. Import replaces the workspace files after confirmation. It
does not run Git or start a container. Use a repository-scoped read-only
token for private repositories. A supplied token replaces the organization's
saved token for that repository. Leaving the field blank uses the saved
token, if present. Tokens are encrypted with the provider master key and
are never returned to the browser or sent to the model.

The feature defaults to off. Before setting `TOSAI_CLOUD_GIT_IMPORT=1`,
configure `TOSAI_CLOUD_GIT_BLOCKED_CIDRS` with the deployment's Toshost
IPv4 and IPv6 ranges. A missing or invalid list prevents downloads.
`TOSAI_CLOUD_GIT_HOSTS` optionally narrows the supported providers using
a comma-separated list of their public repository hostnames. Imports are
limited to five attempts per organization per rolling hour. The existing
workspace entry, per-file, and plan storage limits apply.
