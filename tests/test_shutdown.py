import http.client
import json
import os
import socket
import subprocess
import sys
import time

from tosai.orchestrator import state


def test_serve_shutdown_releases_lock_with_open_sse(monkeypatch):
    monkeypatch.setenv("TOSAI_API_TOKENS", "shutdown:staff:viewer")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with subprocess.Popen(
        [sys.executable, "-m", "tosai.orchestrator.cli", "serve", "--port", str(port)],
        env=os.environ.copy(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as server:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        auth = {"Authorization": "Bearer shutdown", "Content-Type": "application/json"}
        try:
            deadline = time.monotonic() + 20
            while True:
                try:
                    conn.request("GET", "/health")
                    assert conn.getresponse().read()
                    break
                except (OSError, http.client.HTTPException):
                    conn.close()
                    assert server.poll() is None and time.monotonic() < deadline
                    time.sleep(0.05)
            conn.request("POST", "/sessions", "{}", auth)
            sid = json.loads(conn.getresponse().read())["id"]
            conn.request("GET", f"/sessions/{sid}/stream", headers=auth)
            stream = conn.getresponse()
            assert stream.status == 200
            assert stream.readline().startswith(b"id:")
            server.terminate()
            # Some Uvicorn versions reraise the signal after completing shutdown.
            assert server.wait(timeout=5) in (0, -15)
            with state.active_api():
                pass
        finally:
            if server.poll() is None:
                server.kill()
            conn.close()
