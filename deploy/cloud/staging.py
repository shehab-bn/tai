"""Verify or roll back a dedicated, loopback-only TosAI staging instance."""
import argparse
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from backup import restore

ROOT = Path("/opt/tosai")
STATE = Path("/var/lib/tosai")
CONFIG = Path("/etc/tosai/cloud.conf")
SERVICES = ("tosai-api.service", "tosai-web.service")
KEYS = {"TOSAI_APPROVAL_KEY", *(f"TOSAI_{name}_MASTER_KEY" for name in ("PROVIDER", "ATTACHMENT", "SSH"))}
CREDENTIALS = {
    "ai_providers": "ciphertext IS NOT NULL",
    "ai_provider_keys": "1",
    "web_search_key": "1",
    "web_grounding_config": "encrypted IS NOT NULL",
    "connector_grants": "ciphertext IS NOT NULL",
    "connectors": "ciphertext IS NOT NULL",
    "repo_import_credentials": "1",
    "client_server_keys": "1",
}
SOCKETS = {"/run/docker.sock", "/run/containerd/containerd.sock", "/run/podman/podman.sock"}


def systemctl(*args):
    return subprocess.check_output(["/usr/bin/systemctl", *args], text=True, timeout=45)


START = (
    "/usr/bin/env TOSAI_MODE=cloud TOSAI_DATA_DIR=/var/lib/tosai TOSAI_SECURE_COOKIE=1 "
    "FORWARDED_ALLOW_IPS=127.0.0.1 /opt/tosai/current/.venv/bin/tosai serve "
    "--host 127.0.0.1 --port 8090",
    "/usr/bin/node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3090",
)
EMPTY_PROPERTIES = (
    "PassEnvironment", "PAMName", "ExecCondition", "ExecStartPre", "ExecStartPost",
    "ExecStop", "ExecStopPost", "RootDirectory", "RootImage", "BindPaths", "BindReadOnlyPaths",
)


def check_launch(props, index):
    command = START[index]
    pattern = (r"\{ path=" + re.escape(command.split()[0]) + r" ; argv\[\]="
               + re.escape(command) + r" ; ignore_errors=no ; [^{}]* \}")
    environment = "" if index == 0 else "NODE_ENV=production"
    files = f"{CONFIG} (ignore_errors=no)" if index == 0 else ""
    directory = ROOT / ("current" if index == 0 else "current/web")
    if (not re.fullmatch(pattern, props.get("ExecStart", ""))
            or props.get("Environment") != environment
            or props.get("EnvironmentFiles", "") != files
            or props.get("WorkingDirectory") != str(directory)
            or any(props.get(name, "") for name in EMPTY_PROPERTIES)):
        raise ValueError("Unexpected effective staging launch configuration")


def stop_units():
    failed = False
    for unit in SERVICES:
        try:
            systemctl("stop", unit)
        except (OSError, subprocess.SubprocessError):
            failed = True
    for unit in SERVICES:
        try:
            state = systemctl("show", "--value", "-p", "ActiveState", unit).strip()
            failed |= state != "inactive"
        except (OSError, subprocess.SubprocessError):
            failed = True
    if failed:
        raise ValueError("Could not confirm both staging units stopped")


def check_release_environment(release):
    # Both application loaders can read environment files from the release.
    for directory in (release, release / "web"):
        if not directory.is_dir():
            continue
        if any(path.name == ".env" or (
            path.name.startswith(".env.") and path.name != ".env.example"
        ) for path in directory.iterdir()):
            raise ValueError("Unexpected environment file in the staging release")


def check_units():
    check_release_environment((ROOT / "current").resolve(strict=True))
    properties = ("LoadState", "NeedDaemonReload", "IPAddressAllow", "IPAddressDeny", "InaccessiblePaths",
                  "ExecStart", "Environment", "EnvironmentFiles", "WorkingDirectory", *EMPTY_PROPERTIES)
    for index, unit in enumerate(SERVICES):
        props = dict(line.split("=", 1) for line in systemctl(
            "show", "--all", "-p", ",".join(properties), unit
        ).splitlines())
        if (props.get("LoadState") != "loaded"
                or props.get("NeedDaemonReload") != "no"
                or set(props.get("IPAddressAllow", "").split()) != {"127.0.0.0/8", "::1/128"}
                or set(props.get("IPAddressDeny", "").split()) != {"0.0.0.0/0", "::/0"}
                or not SOCKETS <= {path.lstrip("-") for path in props.get("InaccessiblePaths", "").split()}):
            raise ValueError(f"Missing effective staging restrictions for {unit}")
        check_launch(props, index)
    if systemctl("list-units", "--no-legend", "--plain",
                 "--state=active,activating,reloading,deactivating", "tosai-web-fetch*").strip():
        raise ValueError("Fetch worker or socket is active")


def check_state(state, config):
    seen = set()
    for line in config.read_text(encoding="ascii").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, _, value = line.partition("=")
        if name not in KEYS or name in seen or not re.fullmatch(r"[A-Za-z0-9_=-]+", value):
            raise ValueError("Staging environment must contain only generated key settings")
        seen.add(name)
    if seen != KEYS:
        raise ValueError("Staging environment is missing generated key settings")
    with closing(sqlite3.connect((state / "tosai.db").as_uri() + "?mode=ro", uri=True)) as con:
        if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Staging SQLite integrity check failed")
        for table, condition in CREDENTIALS.items():
            columns = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            if columns and (condition.startswith("ciphertext") and "ciphertext" not in columns):
                if table == "connector_grants":
                    continue  # Legacy grants had no credentials.
                raise ValueError(f"Unrecognized credential schema in {table}")
            if columns and con.execute(f"SELECT 1 FROM {table} WHERE {condition} LIMIT 1").fetchone():
                raise ValueError(f"Remove saved integration credentials from staging ({table})")


def rollback(release, archive, keys, manifest):
    release = release.resolve(strict=True)
    if (release.parent != ROOT / "releases" or not (release / ".venv/bin/tosai").is_file()
            or not (release / "deploy/cloud/smoke.sh").is_file()):
        raise ValueError("Expected a built release directly under /opt/tosai/releases")
    current = ROOT / "current"
    if not current.is_symlink() or STATE.is_symlink() or CONFIG.is_symlink():
        raise ValueError("Expected a release symlink and regular staging state and configuration")
    check_release_environment(release)
    check_units()
    with tempfile.TemporaryDirectory(prefix=".tosai-restore-", dir=STATE.parent) as scratch:
        restored = Path(scratch) / "restore"
        restore(archive, keys, restored, manifest=manifest, release=release)
        check_state(restored / "state", restored / "secrets/cloud.conf")
        saved = Path(tempfile.mkdtemp(prefix="tosai-candidate-", dir=STATE.parent))
        # Keep the candidate config on its own filesystem, separately from state.
        config_saved = Path(tempfile.mkdtemp(prefix="candidate-", dir=CONFIG.parent))
        shutil.copy2(restored / "secrets/cloud.conf", config_saved / "incoming")
        (config_saved / "incoming").chmod(0o600)
        with tempfile.TemporaryDirectory(prefix=".tosai-release-", dir=ROOT) as link_dir:
            link = Path(link_dir) / "current"
            link.symlink_to(release)
            try:
                stop_units()
                print(f"Candidate state: {saved}; candidate config: {config_saved}", flush=True)
                shutil.copy2(CONFIG, config_saved / "cloud.conf")
                (saved / "release").write_text(str(current.resolve(strict=True)) + "\n")
                for directory, dirs, files in os.walk(restored / "state"):
                    os.chown(directory, STATE.stat().st_uid, STATE.stat().st_gid)
                    for name in files:
                        os.chown(Path(directory) / name, STATE.stat().st_uid, STATE.stat().st_gid)
                STATE.rename(saved / "state")
                (restored / "state").rename(STATE)
                (config_saved / "incoming").replace(CONFIG)
                link.replace(current)
                check_units()
                check_state(STATE, CONFIG)
                systemctl("start", *SERVICES)
                subprocess.run(["/bin/sh", release / "deploy/cloud/smoke.sh"], check=True, timeout=20)
                check_units()
                check_state(STATE, CONFIG)
            except BaseException:
                stop_units()
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    command = commands.add_parser("rollback")
    for name in ("release", "state_archive", "key_archive", "manifest"):
        command.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "check":
            check_units()
            check_state(STATE, CONFIG)
        else:
            rollback(args.release, args.state_archive, args.key_archive, args.manifest)
    except ValueError as exc:
        if str(exc) == "Could not confirm both staging units stopped":
            parser.exit(1, "Rollback failed and shutdown could not be verified for both staging units.\n")
        parser.exit(1, "Staging verification failed. Check the staging policy, backup, and service status.\n")
    except (OSError, sqlite3.Error, subprocess.SubprocessError, KeyError):
        # Never emit configuration values, database rows, or subprocess output.
        parser.exit(1, "Staging verification failed. Check the staging policy, backup, and service status.\n")
    print("Staging checks passed.")


if __name__ == "__main__":
    main()
