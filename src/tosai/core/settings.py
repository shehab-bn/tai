"""Paths and config loading. Everything is overridable by env so tests and
other machines don't depend on this Mac's layout."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _path(env: str, default: Path) -> Path:
    v = os.environ.get(env)
    return Path(v).expanduser() if v else default


def config_dir() -> Path:
    return _path("TOSAI_CONFIG_DIR", PROJECT_ROOT / "config")


def data_dir() -> Path:
    d = _path("TOSAI_DATA_DIR", PROJECT_ROOT / "data")
    d.mkdir(parents=True, exist_ok=True)
    return d


def cloud_mode() -> bool:
    return os.environ.get("TOSAI_MODE") == "cloud" or os.environ.get("TOSAI_CLOUD") == "1"


def cloud_git_import_enabled() -> bool:
    return os.environ.get("TOSAI_CLOUD_GIT_IMPORT") == "1"


def registry_path() -> Path:
    # Toshost workspace's deploy-target registry is the source of truth.
    return _path("TOSAI_SERVERS_JSON", _default_registry_path())


def _default_registry_path() -> Path:
    return PROJECT_ROOT.parent / ".localhost-dashboard" / "servers.json"


def require_cloud_isolation() -> None:
    if not cloud_mode():
        return
    if "SSH_AUTH_SOCK" in os.environ:
        raise RuntimeError("Cloud mode requires SSH_AUTH_SOCK to be unset")
    for path in {_default_registry_path(), registry_path()}:
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise RuntimeError("Cloud mode could not verify staff registry isolation") from exc
        raise RuntimeError("Cloud mode requires the staff registry to be absent")


@lru_cache(maxsize=None)
def load_yaml(name: str) -> dict:
    p = config_dir() / name
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text()) or {}


def load_dotenv() -> None:
    """Load TosAI/.env (KEY=value lines) without overriding real env vars."""
    p = PROJECT_ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
