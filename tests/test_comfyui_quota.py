"""Exercise macOS write confinement and capacity on a disposable filesystem."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("TOSAI_TEST_COMFYUI_QUOTA") != "1",
    reason="opt in to mounting a temporary macOS disk image with TOSAI_TEST_COMFYUI_QUOTA=1",
)
def test_worker_writes_are_confined_to_quota_volume(tmp_path):
    image = tmp_path / "quota.dmg"
    volume = tmp_path / "volume"
    volume.mkdir()
    subprocess.run(
        ["hdiutil", "create", "-size", "32m", "-fs", "HFS+", "-volname", "TosAIQuota", str(image)],
        check=True,
        timeout=30,
    )
    subprocess.run(
        ["hdiutil", "attach", "-nobrowse", "-noautoopen", "-mountpoint", str(volume), str(image)],
        check=True,
        timeout=30,
    )
    try:
        outside = tmp_path / "outside"
        outside.mkdir()
        sentinel = outside / "existing"
        sentinel.write_bytes(b"unchanged")
        (volume / "escape").symlink_to(outside, target_is_directory=True)
        launcher = Path(__file__).resolve().parents[1] / "scripts" / "run-comfyui-worker.py"
        with sentinel.open("ab") as redirected_output:
            rejected = subprocess.run(
                [sys.executable, str(launcher), "--seconds", "20", "--file-bytes", str(8 << 20),
                 "--quota-volume", str(volume), "--", sys.executable, "-I", "-c", "print('escaped')"],
                stdout=redirected_output, stderr=subprocess.PIPE, text=True, timeout=5,
            )
        assert rejected.returncode == 2
        assert "requires terminal or piped output" in rejected.stderr
        worker = subprocess.run(
            [sys.executable, str(launcher), "--seconds", "20", "--file-bytes", str(8 << 20),
             "--quota-volume", str(volume), "--",
             sys.executable, "-I", "-c", r"""
import errno
import os
from pathlib import Path
import subprocess
import sys

def assert_denied(write, destination):
    try:
        write(destination)
    except OSError as error:
        assert error.errno in (errno.EPERM, errno.EACCES), error
    else:
        raise AssertionError(f"write escaped quota volume: {destination}")

outside = Path(sys.argv[1])
assert Path.cwd() == Path(os.environ["TMPDIR"])
assert_denied(lambda path: path.write_bytes(b"blocked"), outside / "direct")
assert_denied(lambda path: path.write_bytes(b"blocked"), Path("escape/symlink"))
existing = outside / "existing"
assert_denied(lambda path: path.write_bytes(b"blocked"), existing)
assert_denied(existing.rename, outside / "renamed")
subprocess.run(
    [sys.executable, "-I", "-c",
     "import sys; from pathlib import Path\n"
     "try: Path(sys.argv[1]).touch()\n"
     "except PermissionError: sys.exit(0)\n"
     "sys.exit(1)",
     str(outside / "child")], check=True,
)

output = Path("output")
temp = Path("temp")
output.mkdir()
temp.mkdir()
payload = b"x" * (4 << 20)
completed = []
for index in range(10):
    path = (output if index % 2 == 0 else temp) / str(index)
    try:
        path.write_bytes(payload)
    except OSError as error:
        assert error.errno == errno.ENOSPC, error
        path.unlink()
        break
    completed.append(path)
else:
    raise AssertionError("scratch volume accepted more than its total capacity")

assert len(completed) >= 2
assert all(path.stat().st_size == len(payload) for path in completed)
reclaimed = completed[0]
reclaimed.unlink()
assert (temp / "retry").write_bytes(payload) == len(payload)
""", str(outside.resolve())],
            cwd=outside,
            capture_output=True,
            timeout=30,
        )
        assert worker.returncode == 0, worker.stderr.decode()
        assert list(outside.iterdir()) == [sentinel]
        assert sentinel.read_bytes() == b"unchanged"
    finally:
        subprocess.run(["hdiutil", "detach", str(volume)], check=True, timeout=30)
