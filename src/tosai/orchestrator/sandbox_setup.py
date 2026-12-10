"""Build the default base image on a dedicated local Docker daemon."""
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from . import workspace_runner as runner

DOCKERFILE = b"""FROM node:22-bookworm-slim AS node
FROM ghcr.io/astral-sh/uv:latest AS uv
FROM python:3.13-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
COPY --from=uv /uv /usr/local/bin/uv
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \\
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \\
    && npm install --global --ignore-scripts pnpm@10 yarn@1.22.22 \\
    && pip install --no-cache-dir pillow==13.0.0 "pypdf>=6,<7" \\
    && npm cache clean --force \\
    && node --version && npm --version && pnpm --version && yarn --version \\
    && python --version && pip --version && uv --version && git --version
"""

ANALYSIS_DOCKERFILE = b"""FROM python:3.13-bookworm
RUN pip install --no-cache-dir --only-binary=:all: pandas==2.3.3 numpy==2.5.5 matplotlib==3.11.2 openpyxl==3.1.5 pillow==13.0.0
"""


def socket_path(explicit):
    configured = explicit or os.environ.get("TOSAI_WORKSPACE_DOCKER_SOCKET")
    candidates = [Path(configured)] if configured else [
        Path.home() / ".colima/default/docker.sock", Path("/var/run/docker.sock"),
    ]
    for path in candidates:
        if not path.is_absolute() or any(ord(char) < 32 or char in "'\\\\" for char in str(path)):
            continue
        try:
            if stat.S_ISSOCK(path.stat().st_mode):
                return str(path)
        except OSError:
            continue
    raise ValueError("No local Docker socket found. Start your dedicated Docker or Colima runner, or pass --socket.")


def build(socket):
    with tempfile.TemporaryDirectory() as temp:
        docker = runner._docker(socket, temp)
        subprocess.run([*docker, "version", "--format={{.Server.Version}}"], check=True,
                       env=runner._DOCKER_ENV, stdin=subprocess.DEVNULL, timeout=10)
        return (_build_image(docker, temp, DOCKERFILE, "workspace"),
                _build_image(docker, temp, ANALYSIS_DOCKERFILE, "analysis"))


def _build_image(docker, directory, dockerfile, name):
    iid = Path(directory) / f"{name}-image-id"
    # A Dockerfile on stdin supplies no filesystem build context.
    subprocess.run([*docker, "build", "--iidfile", str(iid), "-"], input=dockerfile,
                   env=runner._DOCKER_ENV, timeout=900, check=True)
    image = iid.read_text().strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("Docker did not return an immutable image ID.")
    return image
