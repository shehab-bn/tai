import http.client
import ipaddress
import socket
import tarfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Thread

import pytest

from tosai.orchestrator import repo_archive, repo_download

TOKEN = "synthetic-read-only-token"
REQUEST = {"url": "https://github.com/owner/repo", "branch": "feature/example"}
PUBLIC = "93.184.216.34"


def tarball(*entries):
    data = BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for path, content, kind in entries:
            member = tarfile.TarInfo(path)
            member.type = kind
            member.size = len(content)
            archive.addfile(member, BytesIO(content))
    return data.getvalue()


def answer(ip):
    family = socket.AF_INET if ipaddress.ip_address(ip).version == 4 else socket.AF_INET6
    address = (ip, 443) if family == socket.AF_INET else (ip, 443, 0, 0)
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", address


@pytest.fixture
def provider(monkeypatch):
    payload = tarball(("wrap/src.txt", b"hello", tarfile.REGTYPE),
                      ("wrap/.env", b"fixture", tarfile.REGTYPE))
    requests, resolutions, pins = [], [], []
    response = {"location": "https://codeload.github.com/owner/repo/legacy.tar.gz/refs/heads/feature/example",
                "body": payload}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            if self.path.startswith("/repos/"):
                self.send_response(302)
                self.send_header("Location", response["location"])
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(response["body"])

        def log_message(self, *_):
            pass

    def resolve(host, deadline):
        resolutions.append(host)
        return [answer(PUBLIC)]

    def dial(host, pin, deadline):
        pins.append((host, pin))
        connection = http.client.HTTPConnection(*server.server_address, timeout=2)
        connection.finish = connection.close
        return connection

    monkeypatch.setenv("TOSAI_CLOUD_GIT_BLOCKED_CIDRS", "192.0.2.0/24")
    monkeypatch.setattr(repo_download, "_resolve", resolve)
    monkeypatch.setattr(repo_download, "PinnedHTTPS", dial)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield response, requests, resolutions, pins
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("ip", [
    "192.168.0.1", "127.0.0.1", "169.254.169.254", "192.0.2.20", "240.0.0.1",
    "100.64.0.1", "224.0.0.1", "::1", "::ffff:8.8.8.8", "64:ff9b::808:808",
    "2606:4700:4700::1111",
])
def test_rejects_any_prohibited_dns_answer(monkeypatch, ip):
    monkeypatch.setenv("TOSAI_CLOUD_GIT_BLOCKED_CIDRS", "192.0.2.0/24,2606:4700::/32")
    monkeypatch.setattr(repo_download, "_resolve", lambda *_: [answer(PUBLIC), answer(ip)])
    with pytest.raises(ValueError):
        repo_download._pin("api.github.com", 0)


@pytest.mark.parametrize("location", [
    "https://gitlab.com/archive", "http://codeload.github.com/archive",
    "https://codeload.github.com:444/archive", "https://codeload.github.com@evil.invalid/archive",
])
def test_refuses_redirect_before_resolving(provider, location):
    provider[0]["location"] = location
    host, _, target = repo_download.repository(**REQUEST)
    with pytest.raises(ValueError):
        repo_download.download(host, target, TOKEN, BytesIO(), 4096)
    assert provider[2] == ["api.github.com"]


def test_rejects_stream_over_limit_and_rechecks_redirect_dns(provider, monkeypatch):
    host, _, target = repo_download.repository(**REQUEST)
    with pytest.raises(ValueError):
        repo_download.download(host, target, None, BytesIO(), 1)
    monkeypatch.setattr(repo_download, "_resolve", lambda host, _: [
        answer(PUBLIC if host == "api.github.com" else "127.0.0.1")])
    with pytest.raises(ValueError):
        repo_download.download(host, target, None, BytesIO(), 4096)


@pytest.mark.parametrize("url", [
    "http://github.com/owner/repo", "https://github.com.evil.invalid/owner/repo",
    "https://github.com:443/owner/repo", "https://user:pass@github.com/owner/repo",
    "https://github.com/owner/repo?token=hidden", "https://github.com/owner/%2e%2e",
])
def test_refuses_noncanonical_repository_url(url):
    with pytest.raises(ValueError):
        repo_download.repository(url, "main")


@pytest.mark.parametrize("path,kind", [
    ("/wrap/abs", tarfile.REGTYPE), ("wrap/../parent", tarfile.REGTYPE),
    ("wrap/symlink", tarfile.SYMTYPE), ("wrap/hardlink", tarfile.LNKTYPE),
    ("elsewhere/second-root", tarfile.REGTYPE), ("wrap/fifo", tarfile.FIFOTYPE),
])
def test_refuses_unsafe_tar_entries(path, kind):
    data = tarball(("wrap/good", b"ok", tarfile.REGTYPE), (path, b"", kind))
    with pytest.raises(ValueError):
        repo_archive.unpack(BytesIO(data), 20)


def test_refuses_tar_limits(monkeypatch):
    data = tarball(("wrap/a", b"abc", tarfile.REGTYPE), ("wrap/b", b"def", tarfile.REGTYPE))
    with pytest.raises(ValueError):
        repo_archive.unpack(BytesIO(data), 5)
    monkeypatch.setattr(repo_archive, "MAX_FILE_BYTES", 2)
    with pytest.raises(ValueError):
        repo_archive.unpack(BytesIO(data), 64)
    monkeypatch.setattr(repo_archive, "MAX_FILE_BYTES", 256 * 1024)
    monkeypatch.setattr(repo_archive, "MAX_FILES", 1)
    with pytest.raises(ValueError):
        repo_archive.unpack(BytesIO(data), 64)


def test_pinned_socket_verifies_original_tls_hostname(tmp_path, monkeypatch):
    import ssl
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    host = "api.github.com"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(minutes=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
            .sign(key, hashes.SHA256()))
    pem, keyfile = tmp_path / "cert.pem", tmp_path / "tls.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem, keyfile)
    sni = []
    context.set_servername_callback(lambda _, hostname, __: sni.append(hostname))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"archive")

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        address = server.server_address
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setattr(repo_download, "_pin", lambda *_: (socket.AF_INET, address))
        try:
            out = BytesIO()
            assert repo_download.download("github.com", f"https://{host}/archive", None, out, 100) == 7
            assert out.read() == b"archive"
            with pytest.raises(ssl.SSLCertVerificationError):
                repo_download.download("github.com", "https://codeload.github.com/archive", None, out, 100)
            assert sni == [host, "codeload.github.com"]
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("url,expected", [
    ("https://gitlab.com/group/nested/repo",
     "https://gitlab.com/api/v4/projects/group%2Fnested%2Frepo/repository/archive.tar.gz?sha=refs%2Fheads%2Fmain"),
    ("https://bitbucket.org/team/repo", "https://api.bitbucket.org/2.0/repositories/team/repo/refs/branches/main"),
])
def test_official_archive_targets(monkeypatch, url, expected):
    assert repo_download.repository(url, "main")[2] == expected
    monkeypatch.setenv("TOSAI_CLOUD_GIT_HOSTS", "github.com")
    with pytest.raises(ValueError):
        repo_download.repository(url, "main")


def test_missing_or_invalid_toshost_ranges_refused_before_dns(monkeypatch):
    def unexpected(*_):
        pytest.fail("DNS must not run without configured blocked ranges.")

    monkeypatch.setattr(repo_download, "_resolve", unexpected)
    monkeypatch.delenv("TOSAI_CLOUD_GIT_BLOCKED_CIDRS", raising=False)
    with pytest.raises(KeyError):
        repo_download._pin("api.github.com", 0)
    monkeypatch.setenv("TOSAI_CLOUD_GIT_BLOCKED_CIDRS", "no")
    with pytest.raises(ValueError):
        repo_download._pin("api.github.com", 0)


def test_bitbucket_archive_uses_verified_branch_commit(monkeypatch):
    requests = []
    sha = "a" * 40

    def fetch(provider, target, token, output, limit, pins, deadline, hosts):
        requests.append((provider, target, hosts))
        if len(requests) == 1:
            output.write(f'{{"target": {{"hash": "{sha}"}}}}'.encode())
            output.seek(0)
        return 42

    monkeypatch.setattr(repo_download, "_fetch", fetch)
    provider, _, target = repo_download.repository("https://bitbucket.org/team/repo", "feature/topic")
    assert repo_download.download(provider, target, None, BytesIO(), 1024) == 42
    assert requests == [
        (provider, "https://api.bitbucket.org/2.0/repositories/team/repo/refs/branches/feature%2Ftopic",
         {"api.bitbucket.org"}),
        (provider, f"https://bitbucket.org/team/repo/get/{sha}.tar.gz",
         {"api.bitbucket.org", "bitbucket.org"}),
    ]
