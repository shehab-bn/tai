from pathlib import Path
import shutil
import subprocess


def test_git_ignores_local_secrets_and_generated_files(tmp_path):
    project = Path(__file__).resolve().parents[1]
    shutil.copyfile(project / ".gitignore", tmp_path / ".gitignore")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    ignored_paths = (
        ".env",
        "data/.gitkeep",
        "data/approval.key",
        "web/node_modules/probe",
        "web/.next/probe",
        "web/tsconfig.tsbuildinfo",
    )
    result = subprocess.run(
        ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "--", *ignored_paths],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == list(ignored_paths)
