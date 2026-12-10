"""Opt-in execution on a dedicated local Docker daemon."""
import json
import os
import re
import sqlite3
import stat
import subprocess
import tarfile
import tempfile
import threading
import uuid
from contextlib import closing
from io import BytesIO

from tosai.core.settings import cloud_mode
from tosai.core.tenancy import connect

from .workspace_process import CANCEL, SECONDS, STOPPED, Limits, capture_attached, project_limits

GLOBAL_CONCURRENCY = 4
_admission = threading.Lock()
_live: set[str] = set()
_cleanup_lock = threading.Lock()
_DOCKER_ENV = {"PATH": os.defpath + ":/opt/homebrew/bin:/usr/local/bin"}


def configuration(*, analysis=False):
    socket = os.environ.get("TOSAI_WORKSPACE_DOCKER_SOCKET", "")
    image = os.environ.get("TOSAI_ANALYSIS_IMAGE" if analysis else "TOSAI_WORKSPACE_IMAGE", "")
    runtime = os.environ.get("TOSAI_WORKSPACE_RUNTIME", "runsc" if cloud_mode() else "runc")
    if runtime not in {"runsc", "runc"} or (cloud_mode() and runtime != "runsc"):
        return None
    if not socket.startswith("/") or not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        return None
    try:
        if stat.S_ISSOCK(os.stat(socket).st_mode):
            return socket, image, runtime
    except OSError:
        pass
    return None


def _docker(socket, config_dir):
    return ["/usr/bin/env", "docker", "--config", config_dir, "--host", f"unix://{socket}"]


def _remove(docker, name):
    try:
        result = subprocess.run(
            [*docker, "rm", "--force", name], env=_DOCKER_ENV, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=5, check=False,
        )
        if result.returncode == 0:
            return True
        remaining = subprocess.check_output(
            [*docker, "ps", "--all", "--quiet", "--filter", f"name=^/{name}$"],
            env=_DOCKER_ENV, stderr=subprocess.DEVNULL, timeout=5,
        )
        return not remaining.strip()
    except (OSError, subprocess.SubprocessError):
        return False


def _clean_run(docker, name, state):
    if state == "reserved":
        return True
    if state == "creating":
        # Prove the create has settled and persist that fact before removing it.
        try:
            observed = subprocess.check_output(
                [*docker, "container", "inspect", "--format={{.Name}}", name],
                env=_DOCKER_ENV, stderr=subprocess.DEVNULL, timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if observed.strip() != f"/{name}".encode():
            return False
        _set_run_state(name, "created")
    return _remove(docker, name)


def _definite_create_rejection(error):
    # A CLI exit alone does not establish whether the daemon handled the request.
    # Only recognize explicit daemon validation failures before allocation.
    message = (error.stderr or b"").strip()
    return any(message.startswith(prefix) for prefix in (
        b"Error response from daemon: unknown or invalid runtime name:",
        b"Error response from daemon: No such image:",
        b'Error response from daemon: invalid mount config for type "bind": bind source path does not exist:',
    ))


def _reserve(socket, name, org_id, org_limit):
    with closing(connect()) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS workspace_runs (
            name TEXT PRIMARY KEY, socket TEXT NOT NULL, org_id INTEGER NOT NULL,
            state TEXT NOT NULL DEFAULT 'reserved'
        )""")
        con.execute("BEGIN IMMEDIATE")
        total, count = con.execute(
            "SELECT COUNT(*), COUNT(CASE WHEN org_id = ? THEN 1 END) FROM workspace_runs",
            (org_id,),
        ).fetchone()
        if count >= org_limit:
            return "Your organization has reached its concurrent workspace run limit."
        if total >= GLOBAL_CONCURRENCY:
            return "The execution runtime is busy."
        con.execute("INSERT INTO workspace_runs(name, socket, org_id) VALUES (?, ?, ?)",
                    (name, socket, org_id))
    _live.add(name)
    return None


def _set_run_state(name, state):
    with closing(connect()) as con, con:
        con.execute("UPDATE workspace_runs SET state = ? WHERE name = ?", (state, name))


def _forget(name):
    with closing(connect()) as con, con:
        con.execute("DELETE FROM workspace_runs WHERE name = ?", (name,))


def _retry_cleanup():
    if not _cleanup_lock.acquire(blocking=False):
        return
    try:
        with _admission, closing(connect()) as con:
            if not con.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'workspace_runs'"
            ).fetchone():
                return
            stale = [(name, socket, state) for name, socket, state in con.execute(
                "SELECT name, socket, state FROM workspace_runs"
            ) if name not in _live]
        for name, socket, state in stale:
            with tempfile.TemporaryDirectory() as config_dir:
                if _clean_run(_docker(socket, config_dir), name, state):
                    _forget(name)
    finally:
        _cleanup_lock.release()


def _stage_analysis_inputs(directory, inputs):
    from pathlib import Path

    from .analysis_inputs import validate_dataset

    root = Path(directory) / "inputs"
    root.mkdir(mode=0o755)
    for index, (filename, content) in enumerate(inputs.items(), start=1):
        suffix = validate_dataset(filename, content)
        target = root / f"{index}{suffix}"
        target.write_bytes(content)
        target.chmod(0o444)
    return str(root)


def _execute(config, files, quota, script, name, on_output=None, *, dependencies=False, output_limit=None, analysis_limits=None, analysis_inputs=None):
    socket, image, runtime = config
    stop = CANCEL.get()
    if stop is not None and stop.is_set():
        return {"error": STOPPED}
    project_command = isinstance(script, tuple)
    try:
        memory = 64 if output_limit is None else 256
        limits = analysis_limits or (project_limits() if project_command else Limits(memory, "0.5", 32, SECONDS))
    except ValueError:
        return {"error": "Invalid project check limits."}
    unpack = 'tar -xf -'
    if dependencies:
        unpack += (' && for dir in node_modules .venv; do '
                   'if [ -d "/tmp/tosai-deps/$dir" ]; then '
                   'ln -s "/tmp/tosai-deps/$dir" "$dir" || exit 1; fi; done')
        unpack += ' && PATH=/tmp/tosai-deps/.venv/bin:$PATH && export PATH'
    bootstrap = (
        ['-i', 'PATH=/usr/local/bin:/usr/bin:/bin', 'HOME=/work', 'TMPDIR=/work',
         '/bin/sh', '-c', unpack + ' && exec "$@" </dev/null', 'workspace', *script]
        if project_command else
        ['-c', 'tar -xf - && exec /bin/sh -c "$1" </dev/null', 'workspace', script]
    )
    archive_stream = tempfile.TemporaryFile if output_limit is None else BytesIO
    staging_root = os.environ.get("TOSAI_ANALYSIS_STAGING_DIR") if analysis_inputs else None
    with tempfile.TemporaryDirectory(dir=staging_root) as config_dir, archive_stream() as archive:
        with tarfile.open(fileobj=archive, mode="w") as tar:
            for path, content in files.items():
                member = tarfile.TarInfo(path)
                # Workspaces store file contents without executable metadata.
                member.mode = 0o755 if project_command else 0o644
                member.size = len(content)
                tar.addfile(member, BytesIO(content))
        archive.seek(0)
        docker = _docker(socket, config_dir)
        mounts = []
        if analysis_inputs:
            try:
                source = _stage_analysis_inputs(config_dir, analysis_inputs)
                if "," in source:
                    raise ValueError("Unsupported staging directory.")
                mounts = ["--mount", f"type=bind,source={source},target=/inputs,readonly"]
            except (OSError, ValueError):
                return {"error": "Analysis dataset could not be staged."}
        mount_flags = "exec" if project_command and analysis_limits is None else "noexec"
        create = [
            *docker, "create", "--name", name, "--pull=never", f"--runtime={runtime}", "--interactive",
            "--network=none", "--ipc=none", "--read-only", "--cap-drop=ALL", "--no-healthcheck",
            "--security-opt=no-new-privileges", "--user=65534:65534",
            f"--memory={limits.memory_mib}m", f"--memory-swap={limits.memory_mib}m",
            f"--cpus={limits.cpus}", f"--pids-limit={limits.pids}",
            "--log-driver=none", "--ulimit=core=0", "--workdir=/work",
            "--tmpfs", f"/work:rw,nosuid,nodev,{mount_flags},mode=1777,size={quota}",
            "--env", "HOME=/work", "--env", "TMPDIR=/work",
            "--entrypoint=/usr/bin/env" if project_command else "--entrypoint=/bin/sh",
            *mounts, image, *bootstrap,
        ]
        try:
            image_config = subprocess.check_output(
                [*docker, "image", "inspect", "--format={{json .Config}}", image],
                env=_DOCKER_ENV, stderr=subprocess.DEVNULL, timeout=5,
            )
            if json.loads(image_config).get("Volumes"):
                return {"error": "Workspace execution requires an image without declared volumes."}
            if stop is not None and stop.is_set():
                return {"error": STOPPED}
            _set_run_state(name, "creating")
            try:
                subprocess.run(create, env=_DOCKER_ENV, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, timeout=5, check=True)
            except subprocess.CalledProcessError as error:
                if _definite_create_rejection(error):
                    _set_run_state(name, "reserved")
                raise
            _set_run_state(name, "created")
            if stop is not None and stop.is_set():
                return {"error": STOPPED}
            return capture_attached([*docker, "start", "--attach", "--interactive", name],
                                    _DOCKER_ENV, archive, limits.seconds, on_output, output_limit)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return {"error": "The local execution runtime is unavailable."}


def _finish(name, socket):
    with closing(connect()) as con:
        state, = con.execute("SELECT state FROM workspace_runs WHERE name = ?", (name,)).fetchone()
    with tempfile.TemporaryDirectory() as config_dir:
        if not _clean_run(_docker(socket, config_dir), name, state):
            return False
    _forget(name)
    return True


def execute(files, quota, script, *, org_id: int, org_limit: int, on_output=None, dependency_image=None, output_limit=None, analysis_limits=None, analysis_inputs=None):
    if analysis_limits is not None and cloud_mode():
        return {"error": "Data analysis is unavailable in Cloud."}
    if analysis_inputs and analysis_limits is None:
        return {"error": "Analysis inputs require the analysis runtime."}
    if analysis_inputs and (len(analysis_inputs) > 8 or sum(map(len, analysis_inputs.values())) > 16 * 1024 * 1024):
        return {"error": "Analysis inputs exceed the batch limit."}
    config = configuration(analysis=True) if analysis_limits is not None else configuration()
    if config is None:
        return {"error": "Workspace execution is unavailable."}
    if dependency_image is not None:
        if analysis_limits is not None or cloud_mode() or not re.fullmatch(r"sha256:[0-9a-f]{64}", dependency_image):
            return {"error": "Invalid dependency image."}
        config = (config[0], dependency_image, config[2])
    socket = config[0]
    name = f"tosai-code-{uuid.uuid4().hex}"
    try:
        _retry_cleanup()
        with _admission:
            error = _reserve(socket, name, org_id, org_limit)
        if error:
            return {"error": error}
        try:
            options = {"dependencies": True} if dependency_image is not None else {}
            if analysis_limits is not None:
                options["analysis_limits"] = analysis_limits
                if analysis_inputs:
                    options["analysis_inputs"] = analysis_inputs
            if output_limit is not None:
                options["output_limit"] = output_limit
            result = _execute(config, files, quota, script, name, on_output, **options)
        finally:
            try:
                removed = _finish(name, socket)
            finally:
                with _admission:
                    _live.remove(name)
        if not removed:
            return {"error": "Docker cleanup could not be confirmed. The execution slot remains occupied."}
        return result
    except (OSError, sqlite3.Error, subprocess.SubprocessError):
        return {"error": "The local execution runtime is unavailable."}
