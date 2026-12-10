import http.client
import json
import shutil
import socket
import ssl
import subprocess
import time
from collections import defaultdict, deque
from contextlib import ExitStack, closing
from pathlib import Path
from threading import Thread

import pytest
import uvicorn

from tosai.core import users
from tosai.orchestrator import api, state

HOST = "tosai.example.invalid"
TEMPLATE = Path(__file__).resolve().parents[1] / "deploy" / "nginx.conf.example"


def test_https_proxy_preserves_auth_and_streaming(tmp_path, monkeypatch):
    nginx = shutil.which("nginx")
    openssl = shutil.which("openssl")
    if not nginx or not openssl:
        pytest.skip("local HTTPS integration requires nginx and openssl")

    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", f"/CN={HOST}", "-addext", f"subjectAltName=DNS:{HOST}",
         "-keyout", str(key), "-out", str(cert)],
        check=True, capture_output=True, timeout=15,
    )
    tls = ssl.create_default_context(cafile=str(cert))
    monkeypatch.delenv("TOSAI_API_TOKENS", raising=False)
    monkeypatch.setattr(api.identity, "SECURE_COOKIE", True)
    monkeypatch.setattr(api.identity, "_attempts", defaultdict(deque))
    password = "test-only password for HTTPS"
    users.add_user("https@example.com", "HTTPS", "admin", password)

    with ExitStack() as stack:
        upstream = stack.enter_context(closing(socket.socket()))
        upstream.bind(("127.0.0.1", 0))
        with closing(socket.socket()) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]

        config = TEMPLATE.read_text()
        config = config.replace("listen 443 ssl;", f"listen 127.0.0.1:{port} ssl;")
        config = config.replace(f"/etc/nginx/tls/{HOST}/fullchain.pem", str(cert))
        config = config.replace(f"/etc/nginx/tls/{HOST}/privkey.pem", str(key))
        config = config.replace("127.0.0.1:8090", f"127.0.0.1:{upstream.getsockname()[1]}")
        # Use the same local health endpoint to verify the UI location routing.
        config = config.replace("127.0.0.1:3090", f"127.0.0.1:{upstream.getsockname()[1]}")
        conf = tmp_path / "nginx.conf"
        conf.write_text(f"pid nginx.pid; error_log stderr; events {{}} http {{ access_log off; {config} }}")
        command = [nginx, "-p", str(tmp_path), "-c", str(conf)]
        subprocess.run([*command, "-t"], check=True, capture_output=True, timeout=10)

        server = uvicorn.Server(uvicorn.Config(api.app, forwarded_allow_ips="127.0.0.1"))
        worker = Thread(target=server.run, kwargs={"sockets": [upstream]}, daemon=True)
        worker.start()

        def stop_api():
            server.should_exit = True
            worker.join(timeout=10)

        stack.callback(stop_api)
        process = stack.enter_context(subprocess.Popen([*command, "-g", "daemon off;"]))
        stack.callback(process.terminate)

        # Resolve the placeholder locally while retaining its hostname for TLS and HTTP.
        monkeypatch.setattr(socket, "getaddrinfo", _loopback_dns(socket.getaddrinfo))
        connection = stack.enter_context(closing(http.client.HTTPSConnection(HOST, port, timeout=5, context=tls)))
        for _ in range(100):
            if server.started and process.poll() is None:
                try:
                    connection.connect()
                    break
                except ConnectionRefusedError:
                    pass
            time.sleep(0.03)
        else:
            pytest.fail("local HTTPS proxy did not start")

        _check_proxy(connection, password)


def _loopback_dns(resolve):
    def local_resolve(host, *args, **kwargs):
        return resolve("127.0.0.1" if host == HOST else host, *args, **kwargs)
    return local_resolve


def _check_proxy(connection, password):
    def request(method, path, *, headers=None, body=None):
        connection.request(method, path, body=body, headers=headers or {})
        return connection.getresponse()

    response = request("GET", "/health")
    assert response.status == 200
    assert "max-age=" in response.getheader("Strict-Transport-Security")
    response.read()

    response = request("GET", "/api/me")
    assert response.status == 401
    response.read()

    response = request(
        "POST", "/api/auth/login",
        headers={"Content-Type": "application/json", "X-Forwarded-For": "192.0.2.3"},
        body=json.dumps({"email": "https@example.com", "password": password}),
    )
    assert response.status == 200
    assert set(api.identity._attempts) == {"127.0.0.1"}
    cookie = response.getheader("Set-Cookie")
    assert {"secure", "httponly", "samesite=strict"} <= {
        attribute.lower().strip() for attribute in cookie.split(";")[1:]
    }
    response.read()

    for path, size in (("/api/auth/login", 4097), ("/api/public/chat-share", 257)):
        response = request("POST", path, body="x" * size)
        assert response.status == 413
        response.read()
    results = []
    for _ in range(10):
        response = request("POST", "/api/public/chat-share", body='{"token":"invalid"}')
        results.append(response.status)
        response.read()
    assert results[0] == 404 and results[-1] == 429

    headers = {"Cookie": cookie.split(";", 1)[0], "Content-Type": "application/json"}
    response = request("POST", "/api/sessions", headers=headers, body="{}")
    assert response.status == 403
    response.read()
    response = request("POST", "/api/sessions", headers={**headers, "X-TosAI": "1"}, body="{}")
    assert response.status == 200
    sid = json.loads(response.read())["id"]

    state.append(sid, {"type": "text", "text": "first"})
    state.append(sid, {"type": "text", "text": "second"})
    with request("GET", f"/api/sessions/{sid}/stream", headers={**headers, "Last-Event-ID": "1"}) as stream:
        assert stream.status == 200
        assert stream.getheader("Content-Type").startswith("text/event-stream")
        assert stream.readline() == b"id: 2\n"
        frame = stream.readline()
        assert b"second" in frame and b"first" not in frame
