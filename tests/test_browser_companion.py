import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1] / "apps" / "browser-companion"


def test_companion_extension_requests_only_active_tab_permission():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    assert manifest["manifest_version"] == 3
    assert set(manifest["permissions"]) == {"activeTab", "scripting"}
    assert not manifest.get("host_permissions") and not manifest.get("content_scripts")
    assert "stop-tosai" in manifest["commands"]


def test_companion_action_and_stop_policy_offline():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the local browser policy test.")
    subprocess.run([node, "--test", str(ROOT / "policy.test.mjs")], check=True, timeout=10)
