import subprocess
import sys
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "run-comfyui-worker.py"


def run_worker(tmp_path, code, seconds=5):
    return subprocess.run(
        [sys.executable, str(RUNNER), "--seconds", str(seconds), "--file-bytes", "4096",
         "--", sys.executable, "-I", "-c", code],
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )


def test_worker_can_write_small_output(tmp_path):
    result = run_worker(tmp_path, "from pathlib import Path; Path('output').write_bytes(b'ok')")
    assert result.returncode == 0
    assert (tmp_path / "output").read_bytes() == b"ok"


def test_worker_rejects_quota_path_without_a_mount(tmp_path):
    marker = tmp_path / "started"
    result = subprocess.run(
        [sys.executable, str(RUNNER), "--seconds", "5", "--file-bytes", "4096",
         "--quota-volume", str(tmp_path), "--", sys.executable, "-I", "-c",
         "from pathlib import Path; Path('started').touch()"],
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2
    assert "--quota-volume" in result.stderr
    assert not marker.exists()


def test_worker_file_cap_is_enforced_by_kernel(tmp_path):
    result = run_worker(tmp_path, "from pathlib import Path; Path('output').write_bytes(b'x' * 8192)")
    assert result.returncode != 0
    assert (tmp_path / "output").stat().st_size == 4096


def test_worker_lifetime_terminates_child_group(tmp_path):
    result = run_worker(
        tmp_path,
        "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import time; time.sleep(60)'])",
        seconds=1,
    )
    assert result.returncode == 124
    assert "exceeded its lifetime limit" in result.stderr
