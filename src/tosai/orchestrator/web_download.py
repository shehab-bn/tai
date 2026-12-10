"""Bounded HTTPS downloads for the dedicated web fetch process."""
import os
import re
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

from .repo_download import DownloadTooLarge, PinnedHTTPS, _pin, _remaining

PAGE_TYPES = {"text/html", "text/plain", "application/pdf"}
MAX_BYTES = 2 * 1024**2
TIMEOUT = 12
REDIRECTS = {301, 302, 303, 307, 308}
HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")


def target(url: str):
    if len(url) > 4096 or any(not 33 <= ord(c) <= 126 or c == "\\" for c in url):
        raise ValueError("Invalid page URL.")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not HOST.fullmatch(parsed.netloc)
            or "." not in parsed.netloc or parsed.fragment):
        raise ValueError("Use a public HTTPS URL on the default port.")
    return parsed


def fetch_page(url: str, *, ipv4_only=False) -> tuple[str, str, bytes]:
    """Return the final URL and a bounded, undecoded response."""
    config = os.environ.get("TOSAI_WEB_BLOCKED_CIDRS")
    if not config:
        raise ValueError("Web page reading is not configured.")
    deadline = time.monotonic() + TIMEOUT
    pins = {}
    for _ in range(4):
        parsed = target(url)
        host = parsed.netloc
        if host not in pins:
            pins[host] = _pin(host, deadline, config=config, ipv4_only=ipv4_only)
        conn = PinnedHTTPS(host, pins[host], deadline)
        try:
            path = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
            # Avoid an authority-looking request target.
            if path.startswith("//"):
                raise ValueError("Invalid page path.")
            conn.request("GET", path, headers={"User-Agent": "TosAI", "Accept-Encoding": "identity"})
            with conn.getresponse() as response:
                if response.status in REDIRECTS:
                    location = response.getheader("Location")
                    if not location or any(not 33 <= ord(c) <= 126 or c == "\\" for c in location):
                        raise ValueError("Invalid page redirect.")
                    url = urljoin(url, location)
                    continue
                mime = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if (response.status != 200 or mime not in PAGE_TYPES
                        or response.getheader("Content-Encoding", "identity") != "identity"):
                    raise ValueError("Unsupported page response.")
                length = response.getheader("Content-Length")
                if length is not None and not 0 <= int(length) <= MAX_BYTES:
                    raise DownloadTooLarge
                body = bytearray()
                while chunk := response.read1(65536):
                    _remaining(deadline)
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise DownloadTooLarge
                _remaining(deadline)
                if length is not None and len(body) != int(length):
                    raise ValueError("Incomplete page response.")
                return url, mime, bytes(body)
        finally:
            conn.finish()
    raise ValueError("Too many page redirects.")
