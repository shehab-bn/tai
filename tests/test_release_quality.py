import importlib.util
from pathlib import Path
import re

from test_org_isolation import tenants  # noqa: F401


def test_release_version_and_reserved_filename_guard(tenants):
    _, _, alice, _, _, _ = tenants
    assert re.fullmatch(r"\d+\.\d+\.\d+", alice.get("/version").json()["version"])
    path = Path(__file__).resolve().parents[1] / "scripts" / "check-release-paths.py"
    spec = importlib.util.spec_from_file_location("check_release_paths", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.protected("package/.env.local")
    assert module.protected("data/test.db")
    assert module.protected("example/private.key")
    assert not module.protected("deploy/.env.example")
