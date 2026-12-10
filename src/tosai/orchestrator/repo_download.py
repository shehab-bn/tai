"""Pinned HTTPS downloads from official source archive endpoints."""
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import BoundedSemaphore, Timer
from urllib.parse import quote, urlencode, urljoin, urlsplit

HOSTS = {"github.com", "gitlab.com", "bitbucket.org"}
ARCHIVE_HOSTS = {
    "github.com": {"api.github.com", "codeload.github.com"},
    "gitlab.com": {"gitlab.com"},
    "bitbucket.org": {"bitbucket.org", "api.bitbucket.org"},
}
_dns_pool = ThreadPoolExecutor(max_workers=4)
_dns_slots = BoundedSemaphore(4)


class DownloadTooLarge(ValueError):
    pass


def download_seconds():
    value = os.getenv("TOSAI_CLOUD_GIT_DOWNLOAD_SECONDS", "25")
    return min(120, max(1, int(value))) if re.fullmatch(r"-?[0-9]{1,9}", value) else 25


def repository(url, branch, *, enforce_allowlist=True):
    parsed = urlsplit(url)
    allowed = os.getenv("TOSAI_CLOUD_GIT_HOSTS", ",".join(sorted(HOSTS))).split(",")
    host = parsed.netloc
    repo = parsed.path.removeprefix("/").removesuffix("/").removesuffix(".git")
    parts = repo.split("/")
    if (parsed.scheme != "https" or host not in HOSTS
            or (enforce_allowlist and host not in map(str.strip, allowed))
            or parsed.query or parsed.fragment or len(parts) < 2
            or (host != "gitlab.com" and len(parts) != 2)
            or not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", part) for part in parts)):
        raise ValueError("Invalid repository URL.")
    if (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,127}", branch)
            or any(not part or part.startswith(".") or part.endswith((".", ".lock"))
                   or ".." in part for part in branch.split("/"))):
        raise ValueError("Invalid branch name.")
    ref = quote(f"refs/heads/{branch}", safe="")
    if host == "github.com":
        target = f"https://api.github.com/repos/{repo}/tarball/{ref}"
    elif host == "gitlab.com":
        target = (f"https://gitlab.com/api/v4/projects/{quote(repo, safe='')}/repository/archive.tar.gz?"
                  + urlencode({"sha": f"refs/heads/{branch}"}))
    else:
        target = (f"https://api.bitbucket.org/2.0/repositories/{repo}/refs/branches/"
                  f"{quote(branch, safe='')}")
    return host, repo, target


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _resolve(host, deadline):
    if not _dns_slots.acquire(blocking=False):
        raise TimeoutError
    future = _dns_pool.submit(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    future.add_done_callback(lambda _: _dns_slots.release())
    return future.result(timeout=min(4, _remaining(deadline)))


def _pin(host, deadline, *, config=None, ipv4_only=False):
    if config is None:
        config = os.environ["TOSAI_CLOUD_GIT_BLOCKED_CIDRS"]
    networks = [ipaddress.ip_network(cidr.strip()) for cidr in config.split(",")]
    answers = _resolve(host, deadline)
    if not answers:
        raise ValueError
    for family, _, _, _, address in answers:
        ip = ipaddress.ip_address(address[0])
        if (family not in {socket.AF_INET, socket.AF_INET6} or not ip.is_global
                or ip.is_reserved or ip.is_multicast or ip.is_loopback or ip.is_link_local
                or getattr(ip, "ipv4_mapped", None) or getattr(ip, "sixtofour", None)
                or getattr(ip, "teredo", None)
                or ip in ipaddress.ip_network("64:ff9b::/96")
                or any(ip in network for network in networks)):
            raise ValueError
    for family, _, _, _, address in answers:
        if not ipv4_only or family == socket.AF_INET:
            return family, address
    raise ValueError("No supported IP address.")


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, pin, deadline):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        super().__init__(host, timeout=5, context=context)
        self.pin = pin
        self.deadline = deadline
        self.timer = None

    def connect(self):
        family, address = self.pin
        raw = socket.socket(family, socket.SOCK_STREAM)
        try:
            raw.settimeout(min(5, _remaining(self.deadline)))
            raw.connect(address)
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host,
                                                  do_handshake_on_connect=False)
            self.timer = Timer(_remaining(self.deadline), self._interrupt, (self.sock,))
            self.timer.start()
            self.sock.do_handshake()
        except BaseException:
            raw.close()
            self.close()
            raise

    @staticmethod
    def _interrupt(sock):
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def finish(self):
        if self.timer:
            self.timer.cancel()
        self.close()


def download(provider, target, token, output, limit):
    deadline = time.monotonic() + download_seconds()
    try:
        return _download(provider, target, token, output, limit, deadline)
    except (OSError, http.client.HTTPException, ValueError):
        _remaining(deadline)
        raise


def _download(provider, target, token, output, limit, deadline):
    pins = {}
    if provider == "bitbucket.org":
        # The archive endpoint takes any revision. Resolve the exact branch
        # first, so a missing branch cannot silently import a tag or commit.
        branch_info = BytesIO()
        _fetch(provider, target, token, branch_info, 65536, pins, deadline,
               {"api.bitbucket.org"})
        try:
            commit = json.load(branch_info)["target"]["hash"]
            if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
                raise ValueError
        except (KeyError, TypeError, RecursionError):
            raise ValueError from None
        repo = urlsplit(target).path.split("/")[3:5]
        target = f"https://bitbucket.org/{'/'.join(repo)}/get/{commit}.tar.gz"
    return _fetch(provider, target, token, output, limit, pins, deadline, ARCHIVE_HOSTS[provider])


def _fetch(provider, target, token, output, limit, pins, deadline, hosts):
    for _ in range(4):
        parsed = urlsplit(target)
        host = parsed.netloc
        if parsed.scheme != "https" or host not in hosts or parsed.fragment:
            raise ValueError
        if host not in pins:
            pins[host] = _pin(host, deadline)
        conn = PinnedHTTPS(host, pins[host], deadline)
        try:
            headers = {"User-Agent": "TosAI", "Accept-Encoding": "identity"}
            # Credentials are only sent on the original official endpoint.
            if token:
                headers["PRIVATE-TOKEN" if provider == "gitlab.com" else "Authorization"] = (
                    token if provider == "gitlab.com" else f"Bearer {token}")
            path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
            conn.request("GET", path, headers=headers)
            with conn.getresponse() as response:
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.getheader("Location")
                    if not location or any(ord(c) <= 32 or ord(c) >= 127 for c in location):
                        raise ValueError
                    target = urljoin(target, location)
                    token = None
                    continue
                if response.status != 200 or response.getheader("Content-Encoding", "identity") != "identity":
                    raise ValueError
                length = response.getheader("Content-Length")
                if length is not None and int(length) > limit:
                    raise DownloadTooLarge
                if length is not None and int(length) < 0:
                    raise ValueError
                size = 0
                while chunk := response.read1(65536):
                    _remaining(deadline)
                    size += len(chunk)
                    if size > limit:
                        raise DownloadTooLarge
                    output.write(chunk)
                _remaining(deadline)
                if length is not None and size != int(length):
                    raise ValueError
                output.seek(0)
                return size
        finally:
            conn.finish()
    raise ValueError
