import runpy
import tarfile
from pathlib import Path

import pytest

TOOLS = runpy.run_path(str(Path(__file__).resolve().parents[1] / "deploy/cloud/backup.py"))


def test_backup_restore_stores_state_and_keys_separately(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "synthetic.db").write_bytes(b"fixture")
    (state / "approval.key").write_bytes(b"synthetic-approval")
    config = tmp_path / "config"
    config.write_bytes(b"synthetic-key")
    archive = tmp_path / "backup.tar.gz"
    keys = tmp_path / "keys.tar.gz"
    TOOLS["backup"](archive, keys, state, config)
    with tarfile.open(archive) as payload:
        assert payload.getnames() == ["state", "state/synthetic.db"]
    with tarfile.open(keys) as payload:
        assert payload.getnames() == ["secrets/cloud.conf", "secrets/approval.key"]
    target = tmp_path / "restored"
    TOOLS["restore"](archive, keys, target)
    assert (target / "state/synthetic.db").read_bytes() == b"fixture"
    assert (target / "state/approval.key").read_bytes() == b"synthetic-approval"
    key = target / "secrets/cloud.conf"
    assert key.read_bytes() == b"synthetic-key"
    assert key.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        TOOLS["restore"](archive, keys, target)
    with pytest.raises(FileExistsError):
        TOOLS["backup"](archive, keys, state, config)


def test_restore_rejects_symlinks_before_extracting(tmp_path):
    archive = tmp_path / "invalid.tar.gz"
    with tarfile.open(archive, "w:gz") as payload:
        state = tarfile.TarInfo("state")
        state.type = tarfile.DIRTYPE
        payload.addfile(state)
    keys = tmp_path / "keys.tar.gz"
    with tarfile.open(keys, "w:gz") as payload:
        config = tarfile.TarInfo("secrets/cloud.conf")
        config.type = tarfile.SYMTYPE
        config.linkname = "/outside"
        payload.addfile(config)
    target = tmp_path / "restored"
    with pytest.raises(ValueError, match="regular"):
        TOOLS["restore"](archive, keys, target)
    assert not list(target.iterdir())


def test_generate_keys_creates_a_private_non_overwriting_file(tmp_path):
    import base64
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[1] / "deploy/cloud/generate-keys.py"
    config = tmp_path / "cloud.conf"
    first = subprocess.run([sys.executable, str(script), str(config)], capture_output=True, check=True)
    assert first.stdout == first.stderr == b""
    assert config.stat().st_mode & 0o777 == 0o600
    saved = config.read_bytes()
    fields = dict(line.split(b"=", 1) for line in saved.splitlines())
    assert len(fields) == 4
    for scope in (b"PROVIDER", b"ATTACHMENT", b"SSH"):
        assert len(base64.urlsafe_b64decode(fields[b"TOSAI_" + scope + b"_MASTER_KEY"])) == 32
    assert subprocess.run([sys.executable, str(script), str(config)], capture_output=True).returncode != 0
    assert config.read_bytes() == saved



def test_backup_refuses_while_api_holds_state_lock(tmp_path):
    import fcntl

    state = tmp_path / "state"
    state.mkdir()
    config = tmp_path / "config"
    config.write_text("synthetic")
    archive = tmp_path / "state.tar.gz"
    keys = tmp_path / "keys.tar.gz"
    with (state / "tosai-api.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ValueError, match="API is active"):
            TOOLS["backup"](archive, keys, state, config)
    assert not archive.exists() and not keys.exists()
