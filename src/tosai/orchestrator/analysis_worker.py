"""Collect only bounded, regular result files inside the disposable container."""
import base64
import json
import os
import stat
import subprocess
import sys

OUTPUT_BYTES = 1024 * 1024
NAMES = ("result.txt", "result.csv", "chart.png")


def main():
    os.mkdir("output", 0o700)
    directory = os.open("output", os.O_DIRECTORY)
    try:
        subprocess.run([sys.executable, "-I", "analysis.py"], check=True, stdout=subprocess.DEVNULL)
        result = {}
        remaining = OUTPUT_BYTES
        for name in NAMES:
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            except FileNotFoundError:
                continue
            with os.fdopen(fd, "rb") as file:
                meta = os.fstat(file.fileno())
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > remaining:
                    raise ValueError("Invalid analysis output file.")
                raw = file.read(remaining + 1)
                if len(raw) > remaining:
                    raise ValueError("Analysis output limit exceeded.")
                remaining -= len(raw)
                result[name] = base64.b64encode(raw).decode("ascii")
        print(json.dumps(result))
    finally:
        os.close(directory)


if __name__ == "__main__":
    main()
