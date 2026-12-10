"""Resource limits shared by the media tools."""
import asyncio
import json
import shutil
import sys
from pathlib import Path

import httpx

FILE_LIMIT = 256 * 1024**2
JSON_LIMIT = 2 * 1024**2
LOG_LIMIT = 128 * 1024
FORMATS = {
    ".mp4": "mov", ".mov": "mov", ".m4a": "mov", ".mkv": "matroska",
    ".webm": "matroska", ".mp3": "mp3", ".wav": "wav",
    ".flac": "flac", ".aac": "aac", ".ogg": "ogg",
}


def read_json(path: Path):
    with path.open("rb") as source:
        body = source.read(JSON_LIMIT + 1)
    if len(body) > JSON_LIMIT:
        raise ValueError("JSON file exceeds size limit")
    return json.loads(body)


def input_args(path: Path) -> tuple[str, ...]:
    if not path.is_file() or path.stat().st_size > FILE_LIMIT:
        raise ValueError("media input must be a regular file within the size limit")
    fmt = FORMATS.get(path.suffix.lower())
    if fmt is None:
        raise ValueError("unsupported media input format")
    args = ("-protocol_whitelist", "file", "-f", fmt)
    if fmt == "mov":
        args += ("-enable_drefs", "0")
    return (*args, "-i", str(path))


async def receive(client: httpx.AsyncClient, method: str, url: str, *,
                  limit: int = JSON_LIMIT, dest=None, **kwargs) -> bytes:
    body = bytearray()
    size = 0
    async with client.stream(method, url, **kwargs) as response:
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ValueError("compressed ComfyUI responses are unsupported")
        async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
            size += len(chunk)
            if size > limit:
                raise ValueError("ComfyUI response exceeds size limit")
            if dest is None:
                body.extend(chunk)
            else:
                dest.write(chunk)
    return bytes(body)


async def run(*argv: str, cwd: Path, timeout: int) -> tuple[int, str]:
    executable = shutil.which(argv[0])
    if not executable:
        raise RuntimeError(f"{argv[0]} not installed")
    # Install the kernel file-size limit in the child before replacing it with FFmpeg.
    launcher = (
        "import os, resource, sys; "
        "limit = int(sys.argv[1]); "
        "resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit)); "
        "os.execv(sys.argv[2], sys.argv[2:])"
    )
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-c", launcher, str(FILE_LIMIT), executable, *argv[1:],
        cwd=cwd, env={"PATH": "/usr/bin:/bin"},
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        async with asyncio.timeout(timeout):
            out = bytearray()
            while chunk := await proc.stdout.read(8192):
                out.extend(chunk)
                if len(out) > LOG_LIMIT:
                    raise ValueError("media process output exceeds size limit")
            return await proc.wait(), out.decode(errors="replace")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.communicate()
