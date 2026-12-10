"""Reject tracked local-state and credential filenames without reading them."""
import argparse
from pathlib import PurePosixPath
import subprocess


def protected(name):
    parts = PurePosixPath(name).parts
    for part in parts:
        low = part.lower()
        if (low == "data" or low in {".ssh", ".localhost-dashboard"} or
                (low.startswith(".env") and low not in {".env.example"}) or
                low.endswith((".pem", ".p12", ".pfx", ".key"))):
            return True
    return False


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--head", action="store_true", help="Inspect the committed release tree.")
    tree = ["ls-tree", "-r", "--name-only", "-z", "HEAD"] if cli.parse_args().head else ["ls-files", "-z"]
    names = subprocess.check_output(["git", *tree]).decode(errors="replace").split("\0")
    blocked = sum(1 for name in names if name and protected(name))
    if blocked:
        raise SystemExit(f"{blocked} tracked filenames match restricted release paths.")


if __name__ == "__main__":
    main()
