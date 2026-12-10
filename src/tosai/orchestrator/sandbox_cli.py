"""Terminal-only maintenance for the dedicated Staff sandbox."""
import json
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
from io import BytesIO
from uuid import uuid4

import typer
from fastapi import HTTPException

from tosai.core import tenancy
from tosai.core.settings import cloud_mode
from tosai.servers import code

from . import project_deps, projects, sandbox_setup, state, workspace_runner as runner

app = typer.Typer(no_args_is_help=True)


def install_commands(files):
    commands = []
    locks = {
        "package-lock.json": ("npm", "ci", "--ignore-scripts"),
        "pnpm-lock.yaml": ("pnpm", "install", "--frozen-lockfile", "--ignore-scripts"),
        "yarn.lock": ("yarn", "install", "--frozen-lockfile", "--ignore-scripts"),
    }
    selected = [command for name, command in locks.items() if name in files]
    if "package.json" in files or selected:
        if "package.json" not in files or len(selected) != 1:
            raise ValueError("Provide package.json and exactly one supported JavaScript lockfile.")
        commands.extend(selected)
    requirements = sorted(name for name in files if name.startswith("requirements"))
    if "uv.lock" in files:
        if "pyproject.toml" not in files:
            raise ValueError("uv.lock requires pyproject.toml.")
        commands.append(("uv", "sync", "--locked", "--no-install-project", "--no-build"))
    elif requirements:
        if "requirements.txt" in files:
            requirements = ["requirements.txt"]
        if len(requirements) != 1:
            raise ValueError("Provide requirements.txt or one requirements variant.")
        commands.extend([("python", "-m", "venv", ".venv"),
                         (".venv/bin/python", "-m", "pip", "install", "--only-binary=:all:",
                          "-r", requirements[0])])
    elif "pyproject.toml" in files:
        raise ValueError("Provide uv.lock or a requirements file for Python dependencies.")
    if not commands:
        raise ValueError("No supported dependency manifests found.")
    return commands


def build_image(config, files, commands):
    if not files or files != project_deps.manifests(files):
        raise ValueError("Only dependency manifests can enter the installer.")
    socket, image, runtime = config
    name = f"tosai-deps-{uuid4().hex}"
    script = ("umask 022; mkdir /tmp/tosai-deps; cd /tmp/tosai-deps; tar -xf -; "
              + "; ".join(shlex.join(command) + " </dev/null" for command in commands))
    with tempfile.TemporaryDirectory() as profile, tempfile.TemporaryFile() as archive:
        with tarfile.open(fileobj=archive, mode="w") as tar:
            for path, content in files.items():
                member = tarfile.TarInfo(path)
                member.size = len(content)
                tar.addfile(member, BytesIO(content))
        archive.seek(0)
        docker = runner._docker(socket, profile)

        def output(*args, timeout=10):
            return subprocess.check_output([*docker, *args], env=runner._DOCKER_ENV,
                                           stderr=subprocess.DEVNULL, timeout=timeout)

        if json.loads(output("image", "inspect", "--format={{json .Config}}", image)).get("Volumes"):
            raise ValueError("Dependency installation requires an image without declared volumes.")
        try:
            output("create", "--name", name, "--pull=never", f"--runtime={runtime}", "--interactive",
                   "--network=bridge", "--ipc=none", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                   "--user=65534:65534", "--no-healthcheck", "--log-driver=none", "--ulimit=core=0",
                   "--memory=2g", "--memory-swap=2g", "--cpus=2", "--pids-limit=256",
                   "--tmpfs=/home/tosai:rw,nosuid,nodev,mode=1777,size=512m", "--entrypoint=/usr/bin/env",
                   image, "-i", "PATH=/usr/local/bin:/usr/bin:/bin", "HOME=/home/tosai",
                   "/bin/sh", "-ec", script)
            subprocess.run([*docker, "start", "--attach", "--interactive", name],
                           stdin=archive, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env=runner._DOCKER_ENV, timeout=600, check=True)
            digest = output("commit", name, timeout=120).decode().strip()
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise ValueError("Docker did not return an immutable image ID.")
        finally:
            if not runner._remove(docker, name):
                raise ValueError(f"Docker cleanup could not be confirmed for {name}.")
    return digest


@app.command()
def deps(project: str):
    """Install dependencies for a Staff project ID or unique name."""
    if cloud_mode() or not sys.stdin.isatty() or not sys.stdout.isatty():
        typer.echo("Dependency installation requires an interactive Staff terminal.", err=True)
        raise typer.Exit(1)
    config = runner.configuration()
    if config is None:
        typer.echo("Sandbox not set up.", err=True)
        raise typer.Exit(1)
    try:
        with state._db() as con:
            state.project_tables(con)
            rows = con.execute(
                "SELECT id, root FROM api_projects WHERE org_id=? AND (id=? OR name=?) LIMIT 2",
                (tenancy.STAFF_ORG, project, project),
            ).fetchall()
        if len(rows) != 1 or not rows[0][1]:
            raise ValueError("Specify a Staff folder project ID or unique name.")
        project_id, stored_root = rows[0]
        root = projects._folder(stored_root)
        code.parts(root.as_posix().lstrip("/"))
        files = project_deps.read_manifests(root)
        commands = install_commands(files)
        typer.echo("Files: " + ", ".join(sorted(files)))
        for command in commands:
            typer.echo(shlex.join(command))
        if not typer.confirm("Run this install with network access?", default=False):
            return
        image = build_image(config, files, commands)
        with state._db() as con:
            project_deps.table(con)
            con.execute("INSERT OR REPLACE INTO project_dependency_images VALUES (?, ?, ?, ?, ?, ?)",
                        (tenancy.STAFF_ORG, project_id, config[1], config[0],
                         project_deps.fingerprint(files), image))
    except (HTTPException, OSError, ValueError, subprocess.SubprocessError) as error:
        typer.echo(str(error) if isinstance(error, ValueError) else "Dependency installation failed.", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Dependency image recorded: {image}")


@app.command()
def setup(socket: str | None = typer.Option(None, help="Absolute path to the dedicated Docker socket.")):
    """Build and pin the Code Mode and data-analysis sandbox images."""
    try:
        endpoint = sandbox_setup.socket_path(socket)
        typer.echo("Building the workspace and analysis images on the selected local Docker daemon.")
        image, analysis_image = sandbox_setup.build(endpoint)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        typer.echo(str(error) if isinstance(error, ValueError) else "Sandbox image setup failed.", err=True)
        raise typer.Exit(1) from None
    typer.echo("Add these settings to the TosAI service environment, then restart TosAI.")
    typer.echo(f"TOSAI_WORKSPACE_DOCKER_SOCKET={shlex.quote(endpoint)}")
    typer.echo(f"TOSAI_WORKSPACE_IMAGE={image}")
    typer.echo(f"TOSAI_ANALYSIS_IMAGE={analysis_image}")
