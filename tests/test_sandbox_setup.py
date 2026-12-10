import asyncio
import socket
from pathlib import Path

from typer.testing import CliRunner

from tosai.orchestrator import code_changes, code_tools, project_deps, sandbox_cli, sandbox_setup


def test_setup_builds_without_project_context_and_prints_pinned_settings(tmp_path, monkeypatch):
    endpoint = tmp_path.resolve() / "docker.sock"
    image = "sha256:" + "1" * 64
    analysis_image = "sha256:" + "2" * 64
    commands = []

    def docker(args, **kwargs):
        commands.append(args)
        assert args[args.index("--host") + 1] == f"unix://{endpoint}"
        assert set(kwargs["env"]) == {"PATH"}
        if "build" in args:
            assert args[-1] == "-"
            iid = Path(args[args.index("--iidfile") + 1])
            if iid.name == "workspace-image-id":
                for tool in ("node", "npm", "pnpm", "yarn", "python", "pip", "uv", "git"):
                    assert f"{tool} --version".encode() in kwargs["input"]
                iid.write_text(image)
            else:
                assert kwargs["input"] == sandbox_setup.ANALYSIS_DOCKERFILE
                iid.write_text(analysis_image)

    monkeypatch.setattr(sandbox_setup.subprocess, "run", docker)
    with socket.socket(socket.AF_UNIX) as daemon:
        monkeypatch.chdir(tmp_path)
        daemon.bind(endpoint.name)
        result = CliRunner().invoke(sandbox_cli.app, ["setup", "--socket", str(endpoint)])
    assert result.exit_code == 0, result.output
    assert len(commands) == 3
    assert f"TOSAI_WORKSPACE_DOCKER_SOCKET={endpoint}" in result.output
    assert f"TOSAI_WORKSPACE_IMAGE={image}" in result.output
    assert f"TOSAI_ANALYSIS_IMAGE={analysis_image}" in result.output


def test_setup_rejects_missing_local_socket(tmp_path):
    result = CliRunner().invoke(sandbox_cli.app, ["setup", "--socket", str(tmp_path / "missing")])
    assert result.exit_code == 1
    assert "No local Docker socket found" in result.output
    assert "TOSAI_WORKSPACE_IMAGE=" not in result.output


def test_missing_dependencies_surfaces_in_chat(monkeypatch):
    events = []

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(code_tools, "invoke", lambda *a, **kw:
                        '{"error": "' + project_deps.MISSING + '"}')
    asyncio.run(code_changes.dispatch(None, "run_command", {"argv": ["npm", "test"]}, None, emit))
    assert events == [{"type": "project_check_notice", "text": project_deps.MISSING}]
