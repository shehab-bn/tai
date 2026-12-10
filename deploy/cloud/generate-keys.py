"""Create a new mode-0600 systemd environment file. Never print key values."""
import argparse
import base64
import os
import secrets
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
args = parser.parse_args()
with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
    for setting in ("PROVIDER", "ATTACHMENT", "SSH"):
        key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
        out.write(f"TOSAI_{setting}_MASTER_KEY={key}\n")
    out.write(f"TOSAI_APPROVAL_KEY={secrets.token_hex(32)}\n")
