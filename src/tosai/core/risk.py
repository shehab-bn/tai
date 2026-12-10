"""One place that decides how risky a tool call is. Used by the orchestrator
(to ask a human) and by the MCP servers (to refuse without a token)."""
from __future__ import annotations

from .policy import Risk, Verdict, classify_command, url_allowed

# Static risk per tool name (bare name, without the server prefix).
STATIC: dict[str, Risk] = {
    # infra
    "list_servers": Risk.READ,
    "read_file": Risk.READ,
    "service_status": Risk.READ,
    "write_file": Risk.CHANGE,
    "restart_service": Risk.CHANGE,
    # Cloud diagnostics require approval even when the underlying command is read-only.
    "cloud_server_diagnostic": Risk.CHANGE,
    # browser
    "open_page": Risk.READ,
    "page_text": Risk.READ,
    "screenshot": Risk.READ,
    "list_tabs": Risk.READ,
    "click": Risk.CHANGE,
    "fill": Risk.CHANGE,
    # media
    "probe_media": Risk.READ,
    "job_status": Risk.READ,
    "list_jobs": Risk.READ,
    "comfyui_submit": Risk.CHANGE,   # spends GPU time
    "ffmpeg_concat": Risk.CHANGE,    # writes files
    "ffmpeg_add_audio": Risk.CHANGE,
}


def bare(tool: str) -> str:
    # fastmcp multi-server clients prefix names: "infra_run_command"
    for pre in ("infra_", "browser_", "media_"):
        if tool.startswith(pre):
            return tool[len(pre):]
    return tool


def assess(tool: str, args: dict) -> Verdict:
    name = bare(tool)
    if name == "run_command":
        return classify_command(str(args.get("command", "")))
    if name == "open_page":
        v = url_allowed(str(args.get("url", "")))
        if not v.allowed:
            return v
    if name in STATIC:
        return Verdict(STATIC[name], f"{name} is {STATIC[name].name.lower()}")
    # Unknown tool: assume it changes something.
    return Verdict(Risk.CHANGE, f"unclassified tool {name}")
