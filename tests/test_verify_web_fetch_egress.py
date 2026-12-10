import importlib.util
import os
from pathlib import Path

import pytest


@pytest.fixture
def verifier(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "deploy/web-fetch/verify-egress.py"
    spec = importlib.util.spec_from_file_location("verify_egress", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "CONFIG", tmp_path)
    return module


@pytest.mark.parametrize("failure", [
    None, "namespace", "missing", "mount", "symlink", "resolver", "nss",
])
def test_worker_proc_view(verifier, tmp_path, failure):
    proc = tmp_path / "proc"
    worker = proc / "42"
    etc = worker / "root/etc"
    etc.mkdir(parents=True)
    (worker / "ns").mkdir()
    namespace = tmp_path / "namespace"
    namespace.touch()
    worker_namespace = worker / "ns/net"
    if failure == "namespace":
        worker_namespace.touch()
    elif failure != "missing":
        os.link(namespace, worker_namespace)

    approved = tmp_path / "web-fetch-resolv.conf"
    approved.write_text(f"nameserver {'8.8.8.8' if failure == 'resolver' else '9.9.9.9'}\n")
    effective = etc / "resolv.conf"
    if failure == "mount":
        effective.write_bytes(approved.read_bytes())
    elif failure == "symlink":
        effective.symlink_to(approved)
    else:
        os.link(approved, effective)
    (etc / "nsswitch.conf").write_text(
        "hosts: files resolve dns\n" if failure == "nss" else "hosts: files dns\n"
    )
    workers = {"tosai-web-fetch@0.service": (42, "a" * 32)}
    if failure:
        with pytest.raises((OSError, ValueError)):
            verifier.check_workers("9.9.9.9", namespace, workers, proc)
    else:
        verifier.check_workers("9.9.9.9", namespace, workers, proc)


@pytest.mark.parametrize("listing,pid", [("", "42"), ("tosai-web-fetch@0.service", "0")])
def test_no_verifiable_worker(verifier, monkeypatch, listing, pid):
    monkeypatch.setattr(verifier, "command", lambda *args: listing)
    properties = {"MainPID": pid, "InvocationID": "a" * 32, "ActiveState": "active"}
    monkeypatch.setattr(verifier, "property_value", lambda unit, name: properties[name])
    with pytest.raises(ValueError, match="running fetch worker"):
        verifier.running_workers()


def test_worker_restart_fails_verification(verifier, tmp_path, monkeypatch):
    (tmp_path / "web-fetch.conf").write_text(
        "TOSAI_WEB_BLOCKED_CIDRS=8.8.4.0/24\nTOSAI_WEB_DNS=9.9.9.9\n"
    )
    (tmp_path / "web-fetch-resolv.conf").write_text("nameserver 9.9.9.9\n")
    monkeypatch.setattr(verifier, "command", lambda *args, **kwargs: '{"nftables":[]}')
    properties = {
        "ActiveState": "active", "Requires": "tosai-web-fetch-firewall.service",
        "After": "tosai-web-fetch-firewall.service", "Before": "network-pre.target",
        "Result": "success",
    }
    monkeypatch.setattr(verifier, "property_value", lambda unit, name: properties[name])
    workers = iter([{"worker": (42, "a" * 32)}, {"worker": (42, "b" * 32)}])
    monkeypatch.setattr(verifier, "running_workers", lambda: next(workers))
    monkeypatch.setattr(verifier, "check_workers", lambda *args: None)
    with pytest.raises(ValueError, match="changed during verification"):
        verifier.verify(["8.8.4.0/24"], "9.9.9.9")
