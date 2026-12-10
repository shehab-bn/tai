"""Back up or restore an offline Cloud instance using separate private state and key archives."""
import argparse
import fcntl
import hashlib
import json
import os
import tarfile
import tempfile
from contextlib import ExitStack
from pathlib import Path


def regular(member):
    if not (member.isfile() or member.isdir()):
        raise ValueError("Only regular files and directories are supported")
    return member


def safe_member(member, destination):
    regular(member)
    if not member.name.startswith(("state/", "secrets/")) and member.name not in {"state", "secrets"}:
        raise ValueError("Unexpected archive member")
    if ".." in Path(member.name).parts:
        raise ValueError("Parent traversal in archive")
    return tarfile.data_filter(member, destination).replace(
        mode=0o700 if member.isdir() else 0o600,
    )


def archive_digest(stream):
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
    stream.seek(0)
    return digest


def backup(archive, keys, state, config, *, manifest=None, release=None):
    if not state.is_dir() or not config.is_file() or config.is_symlink():
        raise ValueError("Expected an existing state directory and regular environment file")
    if (manifest is None) != (release is None):
        raise ValueError("Supply both a manifest destination and a release")
    destinations = (archive, keys) if manifest is None else (archive, keys, manifest)
    if len({path.resolve() for path in destinations}) != len(destinations):
        raise ValueError("Use different locations for state and keys")
    if any(path.resolve().is_relative_to(state.resolve()) for path in (*destinations, config)):
        raise ValueError("Keep archive destinations and the environment file outside state")
    lock_name = "tosai-api.lock"
    with ExitStack() as stack:
        flags = os.O_RDWR | os.O_NOFOLLOW
        try:
            lock = os.open(state / lock_name, flags | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            lock = os.open(state / lock_name, flags)
            stack.callback(os.close, lock)
        else:
            stack.callback(os.close, lock)
            owner = state.stat()
            if os.geteuid() == 0:
                os.fchown(lock, owner.st_uid, owner.st_gid)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("TosAI API is active. Stop all state writers before backup.") from None

        def state_member(member):
            return None if member.name in {f"state/{lock_name}", "state/approval.key"} else regular(member)

        temporary = []
        for destination, source, name, filter_member in (
            (archive, state, "state", state_member),
            (keys, config, "secrets/cloud.conf", regular),
        ):
            scratch = stack.enter_context(tempfile.TemporaryDirectory(dir=destination.parent))
            tmp = Path(scratch) / "backup"
            with tarfile.open(tmp, "x:gz") as payload:
                payload.add(source, arcname=name, filter=filter_member)
                if destination == keys:
                    approval_key = state / "approval.key"
                    if approval_key.exists() or approval_key.is_symlink():
                        payload.add(approval_key, arcname="secrets/approval.key", filter=regular)
            tmp.chmod(0o600)
            temporary.append(tmp)

        if manifest is not None:
            with temporary[0].open("rb") as state_file, temporary[1].open("rb") as key_file:
                pair = {"release": str(release.resolve(strict=True)),
                        "state_sha256": archive_digest(state_file),
                        "keys_sha256": archive_digest(key_file)}
            scratch = stack.enter_context(tempfile.TemporaryDirectory(dir=manifest.parent))
            metadata = Path(scratch) / "manifest"
            metadata.write_text(json.dumps(pair) + "\n")
            metadata.chmod(0o600)
            temporary.append(metadata)

        published = []
        try:
            for source, destination in zip(temporary, destinations, strict=True):
                os.link(source, destination)
                published.append(destination)
        except OSError:
            for destination in published:
                destination.unlink()
            raise


def restore(archive, keys, target, *, manifest=None, release=None):
    with archive.open("rb") as state_file, keys.open("rb") as key_file:
        if manifest is not None:
            with manifest.open(encoding="utf-8") as metadata:
                expected = json.loads(metadata.read(4096))
            actual = {"release": str(release.resolve(strict=True)),
                      "state_sha256": archive_digest(state_file),
                      "keys_sha256": archive_digest(key_file)}
            if expected != actual:
                raise ValueError("Backup archives and release do not match the manifest")
        target.mkdir(mode=0o700)
        with tarfile.open(fileobj=state_file, mode="r:gz") as state, tarfile.open(
            fileobj=key_file, mode="r:gz"
        ) as config:
            extract_backup(state, config, target)


def extract_backup(state, config, target):
    members = state.getmembers()
    names = [member.name for member in members]
    secrets = config.getmembers()
    if (len(set(names)) != len(names) or "state" not in names
            or any(name != "state" and not name.startswith("state/") for name in names)
            or [member.name for member in secrets] not in (
                ["secrets/cloud.conf"], ["secrets/cloud.conf", "secrets/approval.key"],
            )):
        raise ValueError("Invalid backup manifest")
    for member in members + secrets:
        safe_member(member, target)
    state.extractall(target, filter=safe_member)
    (target / "secrets").mkdir(mode=0o700)
    config.extractall(target, filter=safe_member)
    approval_key = target / "secrets/approval.key"
    if approval_key.exists():
        approval_key.rename(target / "state/approval.key")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command, paths in (("backup", ("archive", "keys", "state", "config")), ("restore", ("archive", "keys", "target"))):
        sub = commands.add_parser(command)
        for path in paths:
            sub.add_argument(path, type=Path)
        sub.add_argument("--manifest", type=Path)
        sub.add_argument("--release", type=Path)
    args = parser.parse_args()
    if (args.manifest is None) != (args.release is None):
        parser.error("--manifest and --release must be supplied together")
    if args.command == "backup":
        backup(args.archive, args.keys, args.state, args.config, manifest=args.manifest, release=args.release)
    else:
        restore(args.archive, args.keys, args.target, manifest=args.manifest, release=args.release)
