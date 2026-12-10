import sqlite3
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def staging(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "deploy/cloud"))
    import staging

    for name, path in {"ROOT": "opt", "STATE": "var/state", "CONFIG": "etc/cloud.conf"}.items():
        monkeypatch.setattr(staging, name, tmp_path / path)
    staging.STATE.mkdir(parents=True)
    staging.CONFIG.parent.mkdir()
    staging.CONFIG.write_text("".join(f"{key}=synthetic\n" for key in staging.KEYS))
    with sqlite3.connect(staging.STATE / "tosai.db") as con:
        con.execute("CREATE TABLE sample(value)")
        con.execute("INSERT INTO sample VALUES ('baseline')")
    return staging


def test_staging_checks_policy_and_fetch_service(staging, monkeypatch):
    (staging.ROOT / "current").mkdir(parents=True)
    allow = {"addresses": "127.0.0.0/8 ::1/128", "fetch": ""}
    def systemctl(*args):
        if args[0] == "list-units":
            return allow["fetch"]
        index = staging.SERVICES.index(args[-1])
        command = staging.START[index]
        environment = "" if index == 0 else "NODE_ENV=production"
        files = f"{staging.CONFIG} (ignore_errors=no)" if index == 0 else ""
        directory = staging.ROOT / ("current" if index == 0 else "current/web")
        return (f"ExecStart={{ path={command.split()[0]} ; argv[]={command} ; ignore_errors=no ; pid=0 }}\n"
                f"Environment={environment}\nEnvironmentFiles={files}\nWorkingDirectory={directory}\n"
                f"{allow.get('override', '')}"
                "LoadState=loaded\nNeedDaemonReload=no\nIPAddressDeny=0.0.0.0/0 ::/0\n"
                f"IPAddressAllow={allow['addresses']}\n"
                f"InaccessiblePaths={' '.join(staging.SOCKETS)}\n")

    monkeypatch.setattr(staging, "systemctl", systemctl)
    staging.check_units()
    allow["fetch"] = "tosai-web-fetch.socket"
    with pytest.raises(ValueError, match="Fetch"):
        staging.check_units()
    allow.update(fetch="", addresses="127.0.0.0/8 ::1/128 192.0.2.1/32")
    with pytest.raises(ValueError, match="restrictions"):
        staging.check_units()
    allow["addresses"] = "127.0.0.0/8 ::1/128"
    for override in ("Environment=TOSAI_CLOUD_GIT_IMPORT=1\n",
                     "EnvironmentFiles=/unexpected.conf (ignore_errors=no)\n",
                     "ExecStart=/unexpected\n", "ExecStartPre=/unexpected\n"):
        allow["override"] = override
        with pytest.raises(ValueError, match="launch"):
            staging.check_units()


def test_staging_rejects_flags_and_saved_credentials(staging):
    staging.check_state(staging.STATE, staging.CONFIG)
    config = staging.CONFIG.read_text()
    staging.CONFIG.write_text(config + "TOSAI_CLOUD_GIT_IMPORT=1\n")
    with pytest.raises(ValueError, match="only generated"):
        staging.check_state(staging.STATE, staging.CONFIG)
    staging.CONFIG.write_text(config)
    with sqlite3.connect(staging.STATE / "tosai.db") as con:
        con.execute("CREATE TABLE web_grounding_config(encrypted BLOB)")
        con.execute("INSERT INTO web_grounding_config VALUES (NULL)")
    staging.check_state(staging.STATE, staging.CONFIG)
    with sqlite3.connect(staging.STATE / "tosai.db") as con:
        con.execute("UPDATE web_grounding_config SET encrypted = X'01'")
    with pytest.raises(ValueError, match="saved integration credentials"):
        staging.check_state(staging.STATE, staging.CONFIG)


@pytest.mark.parametrize("smoke_fails", [False, True])
def test_staging_rollback_installs_matching_backup(staging, monkeypatch, tmp_path, smoke_fails):
    from backup import backup

    baseline = staging.ROOT / "releases" / "baseline"
    candidate = baseline.with_name("candidate")
    candidate.mkdir(parents=True)
    for release in (baseline, candidate):
        for path in (".venv/bin/tosai", "deploy/cloud/smoke.sh"):
            target = release / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
    current = staging.ROOT / "current"
    current.symlink_to(candidate)
    archive, keys = tmp_path / "state.tar.gz", tmp_path / "keys.tar.gz"
    manifest = tmp_path / "manifest.json"
    backup(archive, keys, staging.STATE, staging.CONFIG, manifest=manifest, release=baseline)
    with sqlite3.connect(staging.STATE / "tosai.db") as con:
        con.execute("UPDATE sample SET value = 'candidate'")
    staging.CONFIG.write_text(staging.CONFIG.read_text().replace("synthetic", "candidate"))
    commands = []
    monkeypatch.setattr(staging, "check_units", lambda: None)
    monkeypatch.setattr(staging, "systemctl", lambda verb, *units: "inactive" if verb == "show" else commands.append(verb))

    def smoke(*args, **kwargs):
        commands.append("smoke")
        if smoke_fails:
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(staging.subprocess, "run", smoke)
    other_state, other_keys = tmp_path / "other-state.tar.gz", tmp_path / "other-keys.tar.gz"
    backup(other_state, other_keys, staging.STATE, staging.CONFIG)
    for path, state_archive, key_archive in ((baseline, archive, other_keys),
                                             (baseline, other_state, keys),
                                             (candidate, archive, keys)):
        with pytest.raises(ValueError, match="do not match"):
            staging.rollback(path, state_archive, key_archive, manifest)
    assert commands == []
    assert current.resolve() == candidate
    if smoke_fails:
        with pytest.raises(subprocess.CalledProcessError):
            staging.rollback(baseline, archive, keys, manifest)
    else:
        staging.rollback(baseline, archive, keys, manifest)

    assert commands == ["stop", "stop", "start", "smoke"] + (["stop", "stop"] if smoke_fails else [])
    assert current.resolve() == baseline
    assert "synthetic" in staging.CONFIG.read_text()
    assert "candidate" in next(staging.CONFIG.parent.glob("candidate-*/cloud.conf")).read_text()
    with sqlite3.connect(staging.STATE / "tosai.db") as con:
        assert con.execute("SELECT value FROM sample").fetchone() == ("baseline",)
    with sqlite3.connect(next(staging.STATE.parent.glob("tosai-candidate-*/state/tosai.db"))) as con:
        assert con.execute("SELECT value FROM sample").fetchone() == ("candidate",)

def test_stop_attempts_and_checks_both_units(staging, monkeypatch):
    calls = []

    def systemctl(verb, *args):
        unit = args[-1]
        calls.append((verb, unit))
        if verb == "stop" and unit == staging.SERVICES[0]:
            raise subprocess.TimeoutExpired("systemctl", 45)
        return "inactive" if unit == staging.SERVICES[0] else "active"

    monkeypatch.setattr(staging, "systemctl", systemctl)
    with pytest.raises(ValueError, match="Could not confirm"):
        staging.stop_units()
    assert calls == [(verb, unit) for verb in ("stop", "show") for unit in staging.SERVICES]

def test_release_environment_rejects_dotenv_symlink(staging):
    release = staging.ROOT / "current"
    release.mkdir(parents=True)
    (release / ".env.example").touch()
    staging.check_release_environment(release)
    (release / ".env").symlink_to(release / "missing")
    with pytest.raises(ValueError, match="environment file"):
        staging.check_release_environment(release)


@pytest.mark.parametrize("web_ready", [True, False])
def test_smoke_waits_for_loopback_readiness(tmp_path, web_ready):
    from os import environ
    import sys

    (tmp_path / "python3").symlink_to(sys.executable)
    for name, script in {
        "sleep": "exit 0",
        "curl": """
case "$*" in
    *8090/health) echo '{"ok": true}' ;;
    *3090/)
        count=0
        if [ -f "$CALLS" ]; then read -r count < "$CALLS"; fi
        echo "$((count + 1))" > "$CALLS"
        [ "$WEB_READY" = yes ] && [ "$count" -gt 0 ] ;;
    *) exit 2 ;;
esac
""",
    }.items():
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + script)
        path.chmod(0o700)

    smoke = Path(__file__).resolve().parents[1] / "deploy/cloud/smoke.sh"
    calls = tmp_path / "calls"
    result = subprocess.run(
        ["/bin/sh", smoke], capture_output=True, timeout=10,
        env={**environ, "PATH": str(tmp_path), "CALLS": str(calls),
             "WEB_READY": "yes" if web_ready else "no"},
    )
    assert result.returncode == (0 if web_ready else 1)
    assert calls.read_text().strip() == ("2" if web_ready else "6")
