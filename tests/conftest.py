import json

import pytest

from tosai.core import settings


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own data dir, key and a fake one-server registry."""
    reg = tmp_path / "servers.json"
    reg.write_text(json.dumps({"servers": [
        {"id": "dead", "host": "127.0.0.1", "ssh": "ssh -p 1 root@127.0.0.1", "user": "root"},
    ]}))
    monkeypatch.setenv("TOSAI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TOSAI_SERVERS_JSON", str(reg))
    monkeypatch.setattr(settings, "_default_registry_path",
                        lambda: tmp_path / "staff" / "servers.json")
    monkeypatch.setenv("TOSAI_APPROVAL_KEY", "test-key")
    yield tmp_path
