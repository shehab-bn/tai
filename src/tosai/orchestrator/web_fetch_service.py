"""One bounded page fetch per systemd-activated Unix socket connection."""
import base64
from http.client import HTTPException
import json
import sys

from .web_download import fetch_page

REQUEST_BYTES = 8192


def serve(source, destination):
    try:
        line = source.readline(REQUEST_BYTES + 1)
        if len(line) > REQUEST_BYTES or not line.endswith(b"\n"):
            raise ValueError
        request = json.loads(line)
        if not isinstance(request, dict) or request.keys() != {"url"}:
            raise ValueError
        if not isinstance(request["url"], str):
            raise ValueError
        url, mime, body = fetch_page(request["url"], ipv4_only=True)
        result = {"url": url, "mime": mime, "body": base64.b64encode(body).decode("ascii")}
    except (OSError, ValueError, RuntimeError, TypeError, HTTPException):
        result = {"error": "Page could not be fetched."}
    destination.write(json.dumps(result, separators=(",", ":")).encode() + b"\n")
    destination.flush()


if __name__ == "__main__":
    serve(sys.stdin.buffer, sys.stdout.buffer)
