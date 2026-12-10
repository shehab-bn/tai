import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize("external", [False, True])
def test_preflight_checks_import_before_collection(tmp_path, external):
    copy = tmp_path / "copy"
    script = copy / "scripts" / "pytest-preflight.py"
    script.parent.mkdir(parents=True)
    shutil.copyfile(SCRIPTS / script.name, script)

    source = (tmp_path / "outside" if external else copy) / "src"
    package = source / "tosai"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("raise RuntimeError('unexpected package import')\n")
    (source / "pytest.py").write_text("def main(args):\n    print('pytest started', *args)\n    return 0\n")

    result = subprocess.run(
        [sys.executable, str(script), "-q"],
        env={**os.environ, "PYTHONPATH": str(source)},
        capture_output=True, text=True, check=False,
    )
    if external:
        assert result.returncode == 1
        assert "requires tosai from this copy" in result.stderr
        assert "pytest started" not in result.stdout
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "pytest started -q"


def test_runner_rejects_sensitive_symlink_before_sync(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / "test-isolated.sh"
    shutil.copyfile(SCRIPTS / script.name, script)
    (tmp_path / ".env").symlink_to(tmp_path / "missing")

    result = subprocess.run(
        ["sh", str(script)], env={"PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    assert "Use a source copy" in result.stderr
