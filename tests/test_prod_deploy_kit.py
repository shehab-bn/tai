"""Offline contract checks. Shell checks use simulated commands and no network."""
import os
from pathlib import Path
import subprocess

KIT = Path(__file__).resolve().parents[1] / "deploy" / "prod-toshost"


def test_prod_scripts_parse_and_rollback_is_scoped():
    for script in KIT.glob("*.sh"):
        subprocess.run(["sh", "-n", str(script)], check=True)
    install = (KIT / "install.sh").read_text()
    rollback = (KIT / "rollback.sh").read_text()
    assert "conf.d.tgz" in install and install.index("nginx -t") < install.index("systemctl reload nginx")
    assert "nginx -t" in rollback and "tai.tos.llc.conf" in rollback
    assert "tar -x" not in rollback
    assert "fetch.socket" not in install and "--baseline" in rollback


def test_prod_nginx_container_and_smoke_keep_expected_boundaries():
    proxy = (KIT / "nginx.conf.example").read_text()
    api = (KIT / "api-container.sh").read_text()
    smoke = (KIT / "smoke.sh").read_text()
    assert "server_name tai.tos.llc" in proxy and "default_server" not in proxy
    assert "proxy_buffering off" in proxy and "proxy_read_timeout 120s" in proxy
    assert "client_max_body_size 4k" in proxy and "client_max_body_size 256" in proxy
    assert "--publish 127.0.0.1:8090:8090" in api and "--memory=768m --memory-swap=768m" in api
    assert "--cap-drop=ALL" in api and "TOSAI_CLIENT_SSH_ENABLED=0" in api
    assert "docker.sock" not in api
    assert "--network=none" in (KIT / "tosai-prod-fetch@.service").read_text()
    assert "https://toshost.com/" in smoke and "tosai-release.txt" in smoke


def _stub(directory, name, script):
    path = directory / name
    path.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
    path.chmod(0o755)


def test_readiness_waits_for_slow_api_and_has_a_bound(tmp_path):
    _stub(tmp_path, "curl", """
count=0
if [ -f probes ]; then count=$(cat probes); fi
count=$((count + 1))
echo "$count" > probes
[ "$count" -ge "$READY_AT" ] || exit 7
echo '{"ok":true}'
""")
    _stub(tmp_path, "sleep", 'test "$1" = 1; echo wait >> waits')
    for ready_at, status, probes in [(19, 0, 19), (62, 1, 61)]:
        for name in ("probes", "waits"):
            (tmp_path / name).unlink(missing_ok=True)
        env = dict(os.environ, PATH=f"{tmp_path}:{os.defpath}", READY_AT=str(ready_at))
        result = subprocess.run(["sh", KIT / "smoke.sh", "--wait-api"],
                                cwd=tmp_path, env=env, capture_output=True, timeout=10)
        assert result.returncode == status
        assert int((tmp_path / "probes").read_text()) == probes
        assert (tmp_path / "waits").read_text().splitlines() == ["wait"] * (probes - 1)
    assert '--wait-api' in (KIT / "install.sh").read_text()
    assert '--wait-api' in (KIT / "rollback.sh").read_text()


def test_smoke_certificate_exception_is_origin_only(tmp_path):
    _stub(tmp_path, "cat", "echo revision")
    _stub(tmp_path, "curl", """
case "$*" in
    *https://toshost.com/) test "$1 $2" = '-q -ksS'; echo 200;;
    *https://tai.tos.llc/*)
        case "$*" in *--insecure*|*' -k'*) exit 1;; esac
        case "$*" in
            */tosai-release.txt) echo revision;;
            */api/health) echo '{"ok":true}';;
            */api/me) echo 401;;
        esac;;
    *) exit 1;;
esac
""")
    env = dict(os.environ, PATH=f"{tmp_path}:{os.defpath}")
    for arguments in (["--baseline"], []):
        subprocess.run(["sh", KIT / "smoke.sh", *arguments], env=env, check=True)


def test_release_builder_refuses_unsupported_build_environments(tmp_path):
    _stub(tmp_path, "uname", 'case "$1" in -s) echo Linux;; -m) echo "$HOST_ARCH";; esac')
    _stub(tmp_path, "docker", """
case "$1" in version) echo "$DAEMON_PLATFORM";; buildx) exit 1;; *) touch unexpected;; esac
""")
    destination = tmp_path / "release"
    for host, daemon in [("aarch64", "linux/amd64"), ("x86_64", "linux/arm64"),
                         ("x86_64", "linux/amd64")]:
        env = dict(os.environ, PATH=f"{tmp_path}:{os.defpath}", TOSAI_BUILD_PLATFORM="linux/amd64",
                   HOST_ARCH=host, DAEMON_PLATFORM=daemon,
                   TOSAI_PYTHON_IMAGE="python@sha256:" + "a" * 64,
                   TOSAI_UV_IMAGE="uv@sha256:" + "b" * 64)
        result = subprocess.run(["sh", KIT / "build-release.sh", destination],
                                cwd=tmp_path, env=env, capture_output=True)
        assert result.returncode == 1
        assert b"Build on native Linux amd64" in result.stderr
        assert not destination.exists() and not (tmp_path / "unexpected").exists()
