"""mcp-media — ComfyUI renders + ffmpeg assembly, as async jobs.

GPU work never blocks the agent loop: comfyui_submit returns a job id at
once; job_status polls ComfyUI. Cloud video APIs (Kling, Veo, …) plug in as
more providers with the same submit/status shape.

Local media files are confined to TOSAI_MEDIA_DIR (default data/media).
ComfyUI executes workflows in its own service. Configure a dedicated worker
with its own filesystem, render deadlines and resource quotas."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import httpx
from fastmcp import FastMCP

from tosai.core import audit
from tosai.core.guard import gate
from tosai.core.settings import data_dir

from tosai.servers.media_limits import FILE_LIMIT, FORMATS, JSON_LIMIT, input_args, read_json, receive, run

mcp = FastMCP("media")


def media_dir() -> Path:
    d = Path(os.environ.get("TOSAI_MEDIA_DIR", data_dir() / "media")).expanduser().resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _inside(name: str) -> Path:
    root = media_dir()
    path = root / name
    if path.is_symlink() or root not in path.resolve().parents:
        raise PermissionError("path is outside the media folder or is a symlink")
    if path.resolve() == root / "jobs.json":
        raise PermissionError("path is reserved for media job state")
    return path.resolve()


def _jobs_file() -> Path:
    path = media_dir() / "jobs.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise PermissionError("invalid media job state file")
    return path


def _load_jobs() -> dict:
    f = _jobs_file()
    return json.loads(f.read_text()) if f.exists() else {}


def _save_job(job: dict) -> None:
    jobs = _load_jobs()
    previous = jobs.get(job["id"])
    if previous and previous["status"] in ("done", "failed"):
        return
    jobs[job["id"]] = job
    dest = _jobs_file()
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        staged = Path(folder) / dest.name
        staged.write_text(json.dumps(jobs, indent=2))
        staged.replace(dest)


def _comfy() -> str:
    return os.environ.get("TOSAI_COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")


async def _render(output: Path, args: tuple[str, ...]) -> tuple[int, str]:
    if output.suffix.lower() not in FORMATS:
        raise ValueError("unsupported media output format")
    with tempfile.TemporaryDirectory(dir=media_dir()) as folder:
        staged = Path(folder) / output.name
        code, log = await run("ffmpeg", "-nostdin", "-y", *args, str(staged),
                              cwd=staged.parent, timeout=120)
        if code == 0:
            if not 0 < staged.stat().st_size < FILE_LIMIT:
                raise ValueError("rendered file exceeds size limit or is empty")
            staged.replace(output)
        return code, log


@mcp.tool(annotations={"readOnlyHint": True})
def list_jobs(limit: int = 20) -> list[dict]:
    """Recent media jobs, newest first."""
    return sorted(_load_jobs().values(), key=lambda j: j["created"], reverse=True)[:limit]


@mcp.tool
async def comfyui_submit(workflow_file: str, inputs: dict | None = None, approval: str | None = None) -> dict:
    """Queue a ComfyUI API-format workflow (JSON in the media folder).
    `inputs` patches nodes: {"<node_id>.<input>": value}."""
    actor = gate("media", "comfyui_submit", {"workflow_file": workflow_file, "inputs": inputs, "approval": approval})
    workflow = _inside(workflow_file)
    if not workflow.is_file():
        raise ValueError("workflow must be a regular file")
    wf = read_json(workflow)
    for key, val in (inputs or {}).items():
        node, field = key.split(".", 1)
        wf[node]["inputs"][field] = val
    body = json.dumps({"prompt": wf, "client_id": "tosai"}).encode()
    if len(body) > JSON_LIMIT:
        raise ValueError("ComfyUI request exceeds size limit")
    async with asyncio.timeout(30), httpx.AsyncClient(trust_env=False) as c:
        response = await receive(c, "POST", f"{_comfy()}/prompt", content=body,
                                 headers={"Content-Type": "application/json"})
    job = {"id": uuid.uuid4().hex[:12], "provider": "comfyui", "remote_id": json.loads(response)["prompt_id"],
           "status": "queued", "created": time.time(), "outputs": []}
    _save_job(job)
    audit.record("media_submit", actor, tool="comfyui_submit", job=job["id"], workflow=workflow_file)
    return job


@mcp.tool(annotations={"readOnlyHint": True})
async def job_status(job_id: str) -> dict:
    """Poll a job; when done, downloads outputs into the media folder."""
    job = _load_jobs().get(job_id)
    if not job:
        raise KeyError(job_id)
    if job["provider"] == "comfyui" and job["status"] not in ("done", "failed"):
        remote_id = quote(job["remote_id"], safe="")
        async with asyncio.timeout(60), httpx.AsyncClient(trust_env=False) as c:
            body = await receive(c, "GET", f"{_comfy()}/history/{remote_id}")
            entry = json.loads(body).get(job["remote_id"])
            if entry:
                st = entry.get("status", {})
                if st.get("status_str") == "error":
                    job["status"] = "failed"
                elif st.get("completed"):
                    job["outputs"] = await _download_outputs(c, job_id, entry)
                    job["status"] = "done"
                else:
                    job["status"] = "running"
        _save_job(job)
    return job


async def _download_outputs(client: httpx.AsyncClient, job_id: str, entry: dict) -> list[str]:
    files = [item for node in entry.get("outputs", {}).values()
             for kind in ("images", "gifs", "videos") for item in node.get(kind, [])]
    if len(files) > 32:
        raise ValueError("too many ComfyUI outputs")
    remaining = FILE_LIMIT
    staged = {}
    with tempfile.TemporaryDirectory(dir=media_dir()) as folder:
        for item in files:
            name = item["filename"]
            if name in ("", ".", "..") or "/" in name or chr(92) in name:
                raise ValueError("invalid ComfyUI output filename")
            dest = _inside(f"{job_id}_{name}")
            if dest in staged:
                continue
            path = Path(folder) / dest.name
            with path.open("xb") as out:
                await receive(client, "GET", f"{_comfy()}/view", dest=out,
                              limit=remaining, params=item)
                remaining -= out.tell()
            staged[dest] = path
        for dest, path in staged.items():
            path.replace(dest)
    return [dest.name for dest in staged]


@mcp.tool(annotations={"readOnlyHint": True})
async def probe_media(file: str) -> dict:
    """ffprobe a file in the media folder."""
    code, out = await run("ffprobe", "-v", "error", "-show_format", "-show_streams",
                          "-of", "json", *input_args(_inside(file)), cwd=media_dir(), timeout=30)
    return json.loads(out) if code == 0 else {"error": out}


@mcp.tool
async def ffmpeg_concat(clips: list[str], output: str, approval: str | None = None) -> dict:
    """Join clips (same codec/size) into one file, no re-encode."""
    actor = gate("media", "ffmpeg_concat", {"clips": clips, "output": output, "approval": approval})
    if not 1 <= len(clips) <= 32:
        raise ValueError("expected 1 to 32 clips")
    paths = [_inside(clip) for clip in clips]
    async with asyncio.timeout(120):
        with tempfile.TemporaryDirectory(dir=media_dir()) as folder:
            workspace = Path(folder)
            entries = []
            remaining = FILE_LIMIT
            for index, path in enumerate(paths):
                name = f"{index}.mkv"
                staged = workspace / name
                code, log = await run("ffmpeg", "-nostdin", *input_args(path),
                                      "-map", "0", "-c", "copy", str(staged),
                                      cwd=workspace, timeout=120)
                if code:
                    break
                remaining -= staged.stat().st_size
                if remaining <= 0:
                    raise ValueError("concat inputs exceed staging size limit")
                entries.append(f"file {name}\n")
            else:
                playlist = workspace / "clips.txt"
                playlist.write_text("".join(entries))
                code, log = await _render(_inside(output), (
                    "-protocol_whitelist", "file", "-f", "concat", "-safe", "1",
                    "-i", str(playlist), "-c", "copy",
                ))
    audit.record("media_concat", actor, tool="ffmpeg_concat", clips=clips, output=output, exit_code=code)
    return {"output": output, "exit_code": code, "log": log if code else ""}


@mcp.tool
async def ffmpeg_add_audio(video: str, audio: str, output: str, approval: str | None = None) -> dict:
    """Lay an audio track (voiceover/music) under a video, cut to the shorter."""
    actor = gate("media", "ffmpeg_add_audio", {"video": video, "audio": audio, "output": output, "approval": approval})
    code, log = await _render(_inside(output), (
        *input_args(_inside(video)), *input_args(_inside(audio)),
        "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest",
    ))
    audit.record("media_mux", actor, tool="ffmpeg_add_audio", video=video, audio=audio, output=output, exit_code=code)
    return {"output": output, "exit_code": code, "log": log if code else ""}


def main() -> None:
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
