from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tosai.core import settings
from tosai.orchestrator import api


@pytest.fixture
def cloud_startup(monkeypatch, tmp_path):
    monkeypatch.setenv("TOSAI_MODE", "cloud")
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    default = tmp_path / "default" / "servers.json"
    configured = tmp_path / "configured.json"
    monkeypatch.setattr(settings, "_default_registry_path", lambda: default)
    monkeypatch.setenv("TOSAI_SERVERS_JSON", str(configured))
    return default, configured


@pytest.mark.parametrize("exposure", ["agent", "empty agent", "default registry", "configured registry", "registry symlink"])
def test_cloud_startup_rejects_staff_resources(cloud_startup, monkeypatch, exposure):
    default, configured = cloud_startup
    if exposure == "agent":
        monkeypatch.setenv("SSH_AUTH_SOCK", "/synthetic/agent.sock")
    elif exposure == "empty agent":
        monkeypatch.setenv("SSH_AUTH_SOCK", "")
    elif exposure == "default registry":
        default.parent.mkdir()
        default.touch()
    elif exposure == "configured registry":
        configured.touch()
    else:
        configured.symlink_to(default)

    def unexpected():
        pytest.fail("Cloud isolation must be checked before accessing the database")

    monkeypatch.setattr(api.users, "has_users", unexpected)
    error = "SSH_AUTH_SOCK" if exposure.endswith("agent") else "staff registry"
    with pytest.raises(RuntimeError, match=error), TestClient(api.app):
        pytest.fail("Cloud API started with a staff resource visible")


def test_cloud_startup_rejects_unverifiable_registry(cloud_startup, monkeypatch):
    registry = Mock()
    registry.lstat.side_effect = PermissionError
    monkeypatch.setattr(settings, "registry_path", lambda: registry)
    has_users = Mock(side_effect=AssertionError("Database accessed before isolation check"))
    monkeypatch.setattr(api.users, "has_users", has_users)

    with pytest.raises(RuntimeError, match="could not verify staff registry isolation"), TestClient(api.app):
        pytest.fail("Cloud API started without verifying staff registry isolation")
    has_users.assert_not_called()


def test_isolated_cloud_startup(cloud_startup, monkeypatch):
    monkeypatch.setattr(api.users, "has_users", lambda: True)
    with TestClient(api.app) as client:
        assert client.get("/me").status_code == 401


def test_staff_startup_allows_staff_resources(cloud_startup, monkeypatch):
    monkeypatch.delenv("TOSAI_MODE")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/synthetic/agent.sock")
    _, configured = cloud_startup
    configured.touch()
    monkeypatch.setattr(api.users, "has_users", lambda: True)
    with TestClient(api.app) as client:
        assert client.get("/me").status_code == 401
