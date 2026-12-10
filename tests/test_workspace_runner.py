"""Offline integration against a preloaded local Linux sandbox."""
import os
import subprocess
from types import SimpleNamespace

import pytest

from tosai.orchestrator import workspace_runner as runner


def test_execution_requires_explicit_local_socket_and_pinned_image(monkeypatch):
    monkeypatch.setenv("TOSAI_WORKSPACE_DOCKER_SOCKET", "tcp://localhost:2375")
    monkeypatch.setenv("TOSAI_WORKSPACE_IMAGE", "debian:13")
    assert runner.execute({}, 4096, "exit 0", org_id=2, org_limit=1) == {"error": "Workspace execution is unavailable."}


@pytest.mark.skipif(not os.environ.get("TOSAI_TEST_WORKSPACE_DOCKER"), reason="requires an offline local Docker image")
def test_local_runtime_isolation_and_limits(monkeypatch):
    socket, _, runtime = runner.configuration()
    run_id = os.urandom(16).hex()
    monkeypatch.setattr(runner.uuid, "uuid4", lambda: SimpleNamespace(hex=run_id))
    files = {"src/main.sh": b"echo workspace-ok\n"}
    script = """
        set -eu
        test "$(id -u)" = 65534
        test "$(ls /sys/class/net)" = lo
        test ! -S /var/run/docker.sock
        test ! -e /work/other-tenant.txt
        test ! -d /Users
        test "$(cat /sys/fs/cgroup/memory.max)" = 67108864
        test "$(cat /sys/fs/cgroup/cpu.max)" = "50000 100000"
        test "$(cat /sys/fs/cgroup/pids.max)" = 32
        if touch /outside 2>/dev/null; then exit 3; fi
        if dd if=/dev/zero of=large bs=1M count=2 2>/dev/null; then exit 4; fi
        rm large
        sh src/main.sh
    """
    assert runner.execute(files, 1024 * 1024, script, org_id=2, org_limit=1) == {"exit_code": 0, "output": "workspace-ok\n"}
    assert runner.execute({}, 1024 * 1024, "test ! -e src/main.sh", org_id=2, org_limit=1)["exit_code"] == 0
    assert "output limit" in runner.execute({}, 1024 * 1024, "yes", org_id=2, org_limit=1)["error"]
    monkeypatch.setattr(runner, "SECONDS", 1)
    assert "time limit" in runner.execute({}, 1024 * 1024, "sleep 60", org_id=2, org_limit=1)["error"]
    remaining = subprocess.check_output(
        ["docker", "--host", f"unix://{socket}", "ps", "--all", "--quiet",
         "--filter", f"name=tosai-code-{run_id}"],
        env={"PATH": os.environ["PATH"]}, timeout=5,
    )
    assert not remaining


def test_cloud_requires_runsc_without_falling_back(monkeypatch):
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    monkeypatch.delenv("TOSAI_WORKSPACE_RUNTIME", raising=False)
    monkeypatch.setenv("TOSAI_WORKSPACE_DOCKER_SOCKET", "/dedicated/docker.sock")
    monkeypatch.setenv("TOSAI_WORKSPACE_IMAGE", "sha256:" + "a" * 64)
    monkeypatch.setattr(runner.stat, "S_ISSOCK", lambda _: True)
    monkeypatch.setattr(runner, "os", SimpleNamespace(
        environ=os.environ, defpath=os.defpath, stat=lambda _: SimpleNamespace(st_mode=0),
    ))
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if kwargs["check"]:
            raise subprocess.CalledProcessError(1, command, stderr=
                b"Error response from daemon: unknown or invalid runtime name: runsc")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, "check_output", lambda *args, **kwargs: b"{}")
    monkeypatch.setattr(runner.subprocess, "run", run)
    for runtime in ("runc", "unknown"):
        monkeypatch.setenv("TOSAI_WORKSPACE_RUNTIME", runtime)
        assert "unavailable" in runner.execute({}, 4096, "true", org_id=2, org_limit=1)["error"]
    assert not commands

    monkeypatch.delenv("TOSAI_WORKSPACE_RUNTIME")
    assert "unavailable" in runner.execute({}, 4096, "true", org_id=2, org_limit=1)["error"]
    create, = commands
    assert "--runtime=runsc" in create
    assert "--network=none" in create


def test_execution_limits_by_org_and_globally(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from threading import Event

    monkeypatch.setattr(runner, "configuration", lambda: ("socket", "image", "runsc"))
    monkeypatch.setattr(runner, "GLOBAL_CONCURRENCY", 3)
    entered = Queue()
    finish = Event()

    def hold(*args):
        entered.put(True)
        assert finish.wait(5)
        raise OSError("synthetic failure")

    monkeypatch.setattr(runner, "_execute", hold)

    def run(org, limit):
        return runner.execute({}, 4096, "true", org_id=org, org_limit=limit)

    with ThreadPoolExecutor(max_workers=3) as pool:
        try:
            first = pool.submit(run, 2, 2)
            second = pool.submit(run, 2, 2)
            entered.get(timeout=5)
            entered.get(timeout=5)
            assert "organization" in run(2, 2)["error"]
            third = pool.submit(run, 3, 1)
            entered.get(timeout=5)
            assert "busy" in run(4, 1)["error"]
        finally:
            finish.set()
        for pending in (first, second, third):
            assert "unavailable" in pending.result(timeout=5)["error"]

    monkeypatch.setattr(runner, "_execute", lambda *args: {"exit_code": 0})
    assert run(2, 1) == run(4, 1) == {"exit_code": 0}


def test_project_checks_use_literal_arguments_and_clean_docker_environments(monkeypatch):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/synthetic/agent")
    monkeypatch.setenv("SYNTHETIC_TOKEN", "synthetic")
    monkeypatch.setattr(runner, "configuration", lambda: ("/local.sock", "image", "runc"))

    def inspect(command, *, env, **kwargs):
        assert set(env) == {"PATH"}
        return b"{}"

    def docker(command, *, env, check, **kwargs):
        assert set(env) == {"PATH"}
        if check:
            assert {"--network=none", "--read-only", "--memory=2048m", "--cpus=2", "--pids-limit=256",
                    "--entrypoint=/usr/bin/env"} <= set(command)
            assert not {"--volume", "--mount", "--privileged"} & set(command)
            assert command[-2:] == ["npm", "test"]
            assert "-i" in command and "HOME=/work" in command
            raise subprocess.CalledProcessError(1, command, stderr=
                b"Error response from daemon: unknown or invalid runtime name: runsc")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, "check_output", inspect)
    monkeypatch.setattr(runner.subprocess, "run", docker)
    monkeypatch.setattr(runner, "GLOBAL_CONCURRENCY", 1)
    for org in (2, 2, 3):
        assert "unavailable" in runner.execute({}, 4096, ("npm", "test"), org_id=org, org_limit=1)["error"]


def test_delayed_create_charges_org_and_global_slots_until_removal(monkeypatch):
    monkeypatch.setattr(runner, "configuration", lambda: ("/local.sock", "image", "runc"))
    monkeypatch.setattr(runner, "GLOBAL_CONCURRENCY", 1)
    def inspect(command, **kwargs):
        if "container" in command:
            if not removal_works:
                raise subprocess.CalledProcessError(1, command)
            return f"/{command[-1]}".encode()
        return b"{}"

    monkeypatch.setattr(runner.subprocess, "check_output", inspect)
    removal_works = False
    starts = []

    def docker(command, **kwargs):
        if "rm" in command:
            return SimpleNamespace(returncode=0 if removal_works else 1)
        starts.append(command)
        raise subprocess.TimeoutExpired(command, 5)

    monkeypatch.setattr(runner.subprocess, "run", docker)

    def run(org):
        return runner.execute({}, 4096, ("pytest",), org_id=org, org_limit=1)

    assert "cleanup" in run(2)["error"]
    assert "organization" in run(2)["error"]
    assert "busy" in run(3)["error"]
    assert len(starts) == 1
    removal_works = True
    assert "unavailable" in run(3)["error"]
    assert len(starts) == 2
    assert not runner._live


@pytest.mark.parametrize("state", ["creating", "created"])
def test_restart_reconciles_survivor_before_releasing_both_limits(monkeypatch, state):
    socket = "/local.sock"
    monkeypatch.setattr(runner, "configuration", lambda: (socket, "image", "runc"))
    monkeypatch.setattr(runner, "GLOBAL_CONCURRENCY", 1)
    monkeypatch.setattr(runner, "_live", set())
    with runner._admission:
        assert runner._reserve(socket, "tosai-code-survivor", 2, 1) is None
    runner._set_run_state("tosai-code-survivor", state)
    # Simulate a fresh process with the same database and daemon.
    monkeypatch.setattr(runner, "_live", set())
    removal_works = False
    attempts = []

    def remove(docker, name):
        assert docker[-1] == f"unix://{socket}"
        attempts.append(name)
        return removal_works

    monkeypatch.setattr(runner, "_remove", remove)
    monkeypatch.setattr(runner.subprocess, "check_output",
                        lambda command, **kwargs: f"/{command[-1]}".encode())
    monkeypatch.setattr(runner, "_execute", lambda *args: {"exit_code": 0})

    def run(org):
        return runner.execute({}, 4096, ("pytest",), org_id=org, org_limit=1)

    assert "organization" in run(2)["error"]
    assert "busy" in run(3)["error"]
    removal_works = True
    assert run(3) == {"exit_code": 0}
    assert run(2) == {"exit_code": 0}
    assert attempts == ["tosai-code-survivor"] * 3


def test_cleanup_timeout_is_not_confirmation(monkeypatch):
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 5)

    monkeypatch.setattr(runner.subprocess, "run", timeout)
    assert not runner._remove(["docker"], "synthetic")


@pytest.mark.skipif(not os.environ.get("TOSAI_TEST_WORKSPACE_DOCKER"), reason="requires an offline local Docker image")
def test_local_project_build_can_execute_snapshot_helpers(monkeypatch, tmp_path):
    from tosai.orchestrator import project_commands

    project = tmp_path / "project"
    project.mkdir()
    (project / "build.sh").write_text(
        "set -eu\n"
        "test ! -e .env.synthetic\n"
        'test -z "${SSH_AUTH_SOCK:-}"\n'
        'test "$(ls /sys/class/net)" = lo\n'
        "if touch /outside 2>/dev/null; then exit 3; fi\n"
        'test "$(wc -c < asset.bin)" -eq 4\n'
        'test "$(cat /sys/fs/cgroup/memory.max)" = 2147483648\n'
        'test "$(cat /sys/fs/cgroup/cpu.max)" = "200000 100000"\n'
        'test "$(cat /sys/fs/cgroup/pids.max)" = 256\n'
        "./helper.sh\n"
        "cp /bin/true ./build-output\n"
        "./build-output\n"
    )
    (project / "helper.sh").write_text("#!/bin/sh\necho synthetic-build-ok\n")
    (project / "asset.bin").write_bytes(bytes([0, 255, 128, 1]))
    (project / ".env.synthetic").write_text("synthetic")
    monkeypatch.setattr(project_commands.projects, "_folder", lambda _: project.resolve())
    snapshot = project_commands._staff_snapshot(str(project))
    assert ".env.synthetic" not in snapshot
    streamed = []
    assert runner.execute(snapshot, 1024 * 1024, ("/bin/sh", "build.sh"), org_id=2, org_limit=1,
                          on_output=streamed.append) == {
        "exit_code": 0, "output": "synthetic-build-ok\n",
    }
    assert "".join(streamed) == "synthetic-build-ok\n"
    assert not (project / "build-output").exists()


def test_restart_after_remove_before_forget(monkeypatch):
    name = "tosai-code-interrupted"
    assert runner._reserve("/local.sock", name, 2, 1) is None
    runner._set_run_state(name, "creating")

    def inspect(command, **kwargs):
        return f"/{name}".encode() if "inspect" in command else b""

    def remove(command, **kwargs):
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, "check_output", inspect)
    monkeypatch.setattr(runner.subprocess, "run", remove)
    # Cleanup removed the container, then the process exited before forgetting it.
    assert runner._clean_run(["docker"], name, "creating")
    monkeypatch.setattr(runner, "_live", set())
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    runner._retry_cleanup()
    monkeypatch.setattr(runner, "GLOBAL_CONCURRENCY", 1)
    assert runner._reserve("/local.sock", "new", 2, 1) is None


def test_project_check_limits_can_be_configured(monkeypatch):
    from tosai.orchestrator import workspace_process

    assert workspace_process.project_limits() == workspace_process.Limits(2048, "2", 256, 600)
    monkeypatch.setenv("TOSAI_PROJECT_CHECK_SECONDS", "900")
    assert workspace_process.project_limits().seconds == 900
    monkeypatch.setenv("TOSAI_PROJECT_CHECK_MEMORY_MIB", "0")
    with pytest.raises(ValueError):
        workspace_process.project_limits()


def test_capture_streams_only_the_capped_bytes():
    from tosai.orchestrator.workspace_process import capture

    streamed = []
    with subprocess.Popen(["/bin/echo", "abcdefgh"], stdout=subprocess.PIPE) as process:
        result = capture(process, output_limit=4, on_output=streamed.append)
    assert streamed == ["abcd"]
    assert result["output"] == "abcd"
    assert "output limit" in result["error"]


def test_missing_analysis_bind_source_is_a_definitive_create_rejection():
    rejected = subprocess.CalledProcessError(
        1, ["docker", "create"], stderr=(
            b'Error response from daemon: invalid mount config for type "bind": '
            b'bind source path does not exist: /synthetic-inputs'
        ),
    )
    assert runner._definite_create_rejection(rejected)
