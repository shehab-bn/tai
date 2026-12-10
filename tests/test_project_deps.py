import sqlite3
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tosai.orchestrator import project_deps, sandbox_cli, state

BASE = "sha256:" + "a" * 64
IMAGE = "sha256:" + "b" * 64
CONFIG = ("/fixture/socket", BASE, "runc")


def test_manifest_snapshot_and_symlink(tmp_path):
    (tmp_path / "package.json").write_bytes(b"{}")
    (tmp_path / "package-lock.json").write_bytes(b"{}")
    (tmp_path / "ordinary.txt").write_bytes(b"excluded")
    assert project_deps.read_manifests(tmp_path.resolve()) == {
        "package.json": b"{}", "package-lock.json": b"{}",
    }
    (tmp_path / "uv.lock").symlink_to("ordinary.txt")
    with pytest.raises(OSError):
        project_deps.read_manifests(tmp_path.resolve())


def test_dependency_identity_and_staleness():
    files = {"uv.lock": b"lock", "pyproject.toml": b"manifest"}
    with sqlite3.connect(":memory:") as con:
        project_deps.table(con)
        con.execute("INSERT INTO project_dependency_images VALUES (?, ?, ?, ?, ?, ?)",
                    (1, "project", BASE, CONFIG[0], project_deps.fingerprint(files), IMAGE))
        assert project_deps.selection(con, 1, "project", CONFIG, files) == IMAGE
        for org, project, config, manifests in [
            (2, "project", CONFIG, files),
            (1, "other", CONFIG, files),
            (1, "project", (CONFIG[0], IMAGE, "runc"), files),
            (1, "project", CONFIG, {**files, "uv.lock": b"new"}),
            (1, "project", CONFIG, {}),
        ]:
            with pytest.raises(ValueError, match="Dependencies not installed"):
                project_deps.selection(con, org, project, config, manifests)


def test_cli_requires_terminal_staff_and_confirmation(monkeypatch, tmp_path):
    root = tmp_path.resolve()
    monkeypatch.setenv("TOSAI_PROJECT_ROOTS", str(root))
    (root / "package.json").write_bytes(b"{}")
    (root / "package-lock.json").write_bytes(b"{}")
    with state._db() as con:
        state.project_tables(con)
        con.execute("INSERT INTO api_projects VALUES (?, ?, ?, ?, ?)",
                    ("project", state.STAFF_ORG, "staff", "Fixture", str(root)))
    monkeypatch.setattr(sandbox_cli.runner, "configuration", lambda: CONFIG)
    calls = []

    def install(config, files, commands):
        calls.append((config, files, commands))
        return IMAGE

    monkeypatch.setattr(sandbox_cli, "build_image", install)
    cli = CliRunner()
    assert cli.invoke(sandbox_cli.app, ["deps", "project"], input="y\n").exit_code == 1
    terminal = SimpleNamespace(isatty=lambda: True)
    monkeypatch.setattr(sandbox_cli, "sys", SimpleNamespace(stdin=terminal, stdout=terminal))
    declined = cli.invoke(sandbox_cli.app, ["deps", "project"], input="n\n")
    assert declined.exit_code == 0 and "npm ci --ignore-scripts" in declined.output
    assert not calls
    accepted = cli.invoke(sandbox_cli.app, ["deps", "project"], input="y\n")
    assert accepted.exit_code == 0, accepted.output
    assert calls == [(CONFIG, {"package.json": b"{}", "package-lock.json": b"{}"},
                      [("npm", "ci", "--ignore-scripts")])]
    with state._db() as con:
        assert project_deps.selection(con, state.STAFF_ORG, "project", CONFIG, calls[0][1]) == IMAGE
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    assert cli.invoke(sandbox_cli.app, ["deps", "project"], input="y\n").exit_code == 1
    assert len(calls) == 1


def test_install_container_gets_only_manifest_archive(monkeypatch):
    import tarfile

    calls = []

    def output(argv, **kwargs):
        calls.append(argv)
        assert kwargs["env"] == sandbox_cli.runner._DOCKER_ENV
        if "inspect" in argv:
            return b"{}"
        if "commit" in argv:
            return IMAGE.encode()
        return b""

    def start(argv, *, stdin, **kwargs):
        assert kwargs["env"] == sandbox_cli.runner._DOCKER_ENV
        with tarfile.open(fileobj=stdin) as tar:
            assert tar.getnames() == ["package.json", "package-lock.json"]

    monkeypatch.setattr(sandbox_cli.subprocess, "check_output", output)
    monkeypatch.setattr(sandbox_cli.subprocess, "run", start)
    monkeypatch.setattr(sandbox_cli.runner, "_remove", lambda docker, name: True)
    files = {"package.json": b"{}", "package-lock.json": b"{}"}
    assert sandbox_cli.build_image(CONFIG, files, sandbox_cli.install_commands(files)) == IMAGE
    create = next(argv for argv in calls if "create" in argv)
    assert "--network=bridge" in create
    assert "--pull=never" in create
    assert "--cap-drop=ALL" in create
    assert "--user=65534:65534" in create
    assert BASE in create
    assert "HOME=/home/tosai" in create
    assert not any(arg.startswith(("--mount", "--volume")) for arg in create)


def test_project_check_dependency_image_is_read_only_and_offline(monkeypatch):
    import subprocess

    runner = sandbox_cli.runner
    monkeypatch.setattr(runner, "configuration", lambda: CONFIG)
    monkeypatch.setattr(runner.subprocess, "check_output", lambda *args, **kwargs: b"{}")
    create = []

    def reject(argv, **kwargs):
        create.extend(argv)
        raise subprocess.CalledProcessError(
            1, argv, stderr=b"Error response from daemon: No such image: fixture",
        )

    monkeypatch.setattr(runner.subprocess, "run", reject)
    result = runner.execute({}, 4096, ("npm", "test"), org_id=state.STAFF_ORG, org_limit=1,
                            dependency_image=IMAGE)
    assert "error" in result
    assert IMAGE in create and BASE not in create
    assert "--network=none" in create and "--read-only" in create
    assert "HOME=/work" in create and "-i" in create
    assert any("ln -s" in arg and "/tmp/tosai-deps" in arg for arg in create)
