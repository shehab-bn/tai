"""Run a local ComfyUI worker with resource limits and optional macOS write confinement."""
import argparse
import os
from pathlib import Path
import resource
import signal
import stat
import subprocess
import sys


SANDBOX = Path("/usr/bin/sandbox-exec")
WRITE_PROFILE = """(version 1)
(allow default)
(deny file-write*)
(allow file-write* (subpath (param "QUOTA_VOLUME")))
"""


def positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("limit must be positive")
    return number


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", required=True, type=positive_int)
    parser.add_argument("--file-bytes", required=True, type=positive_int)
    parser.add_argument("--quota-volume", type=Path, help="confine writes to a macOS mount point")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()

    command = args.command
    volume = None
    env = None
    if args.quota_volume is not None:
        if sys.platform != "darwin" or not os.access(SANDBOX, os.X_OK):
            parser.error("--quota-volume requires macOS sandbox-exec")
        volume = args.quota_volume.resolve()
        if volume == Path("/") or not volume.is_dir() or not volume.is_mount():
            parser.error("--quota-volume must be a dedicated mounted volume")
        for stream in (sys.stdout, sys.stderr):
            if stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                parser.error("--quota-volume requires terminal or piped output, not file redirection")
        command = [str(SANDBOX), "-D", f"QUOTA_VOLUME={volume}", "-p", WRITE_PROFILE, "--", *command]
        env = {**os.environ, "TMPDIR": str(volume), "PYTHONDONTWRITEBYTECODE": "1"}

    _, hard_limit = resource.getrlimit(resource.RLIMIT_FSIZE)
    cap = args.file_bytes if hard_limit == resource.RLIM_INFINITY else min(args.file_bytes, hard_limit)
    resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))

    def stop(signum, _frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    with subprocess.Popen(
        command, cwd=volume, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
    ) as worker:
        try:
            status = worker.wait(timeout=args.seconds)
            return status if status >= 0 else 128 - status
        except subprocess.TimeoutExpired:
            print("ComfyUI worker exceeded its lifetime limit", file=sys.stderr)
            return 124
        finally:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


if __name__ == "__main__":
    sys.exit(main())
