"""Exercise the pinned analysis runtime with synthetic data only."""
import os

import pytest

from tosai.orchestrator import workspace_runner as runner
from tosai.orchestrator.workspace_process import Limits


def test_analysis_image_must_be_pinned(monkeypatch):
    monkeypatch.setenv("TOSAI_ANALYSIS_IMAGE", "analysis:latest")
    assert runner.configuration(analysis=True) is None


@pytest.mark.skipif(
    not (os.getenv("TOSAI_TEST_WORKSPACE_DOCKER") and os.getenv("TOSAI_ANALYSIS_IMAGE")),
    reason="requires a preloaded analysis image",
)
def test_pinned_analysis_image_isolated(monkeypatch):
    monkeypatch.setenv("TOSAI_WORKSPACE_IMAGE", "unused:latest")
    monkeypatch.setenv("SYNTHETIC_HOST_SECRET", "not for container")
    script = b"""
import os
from pathlib import Path
import pandas as pd
import numpy
import matplotlib
import openpyxl
from PIL import Image

assert os.getuid() == 65534
assert os.environ["HOME"] == "/work"
assert "SYNTHETIC_HOST_SECRET" not in os.environ
assert "SSH_AUTH_SOCK" not in os.environ
assert os.listdir("/sys/class/net") == ["lo"]
assert not Path("/var/run/docker.sock").exists()
assert not Path("/Users").exists()
assert "CapEff:\\t0000000000000000" in Path("/proc/self/status").read_text()
try:
    Path("/outside").write_text("must fail")
except OSError:
    pass
else:
    raise AssertionError("root is writable")
dataset = Path("/inputs/1.csv")
try:
    dataset.write_text("must fail")
except OSError:
    pass
else:
    raise AssertionError("dataset is writable")
print(pd.read_csv(dataset).amount.sum())
"""
    result = runner.execute(
        {"probe.py": script},
        16 * 1024 * 1024, ("python", "probe.py"),
        org_id=1, org_limit=1, analysis_limits=Limits(512, "1", 64, 20),
        analysis_inputs={"synthetic.csv": b"amount\n2\n3\n"},
    )
    assert result == {"exit_code": 0, "output": "5\n"}


@pytest.mark.skipif(
    not (os.getenv("TOSAI_TEST_WORKSPACE_DOCKER") and os.getenv("TOSAI_ANALYSIS_IMAGE")),
    reason="requires a preloaded analysis image",
)
@pytest.mark.parametrize(("code", "seconds", "expected"), [
    ("while True: pass", 1, {"error": "Execution exceeded the time limit."}),
    ("allocation = bytearray(256 * 1024 * 1024)", 10, {"exit_code": 137, "output": ""}),
    ("print('a' * 100_000)", 10, {"error": "Execution exceeded the output limit."}),
])
def test_pinned_analysis_image_resource_limits(code, seconds, expected):
    result = runner.execute(
        {}, 1024 * 1024, ("python", "-c", code),
        org_id=1, org_limit=1, analysis_limits=Limits(64, "1", 32, seconds),
        output_limit=1024,
    )
    assert {key: result[key] for key in expected} == expected
