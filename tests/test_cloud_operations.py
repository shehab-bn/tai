from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tosai.core import approval, audit
from tosai.servers.cloud_operations import TOOL, Diagnostic, approval_args, run_diagnostic


@pytest.mark.asyncio
@pytest.mark.parametrize("operation,argv", [
    (Diagnostic.UPTIME, ("uptime",)),
    (Diagnostic.DISK_USAGE, ("df", "-P", "/")),
])
async def test_fixed_diagnostic_requires_single_use_approval(operation, argv):
    org, server = 2, uuid4()
    execute = AsyncMock(return_value="diagnostic output")
    args = approval_args(org, server, operation)

    with pytest.raises(PermissionError):
        await run_diagnostic(org, server, operation, None, execute=execute)
    with pytest.raises(PermissionError):
        await run_diagnostic(
            org, server, operation, approval.mint(TOOL, args, "reviewer", "viewer"),
            execute=execute,
        )
    execute.assert_not_awaited()

    token = approval.mint(TOOL, args, "reviewer", "operator")
    assert await run_diagnostic(org, server, operation, token, execute=execute) == "diagnostic output"
    with pytest.raises(PermissionError):
        await run_diagnostic(org, server, operation, token, execute=execute)
    execute.assert_awaited_once_with(org, server, argv)
    records = audit.tail(org_id=org)
    assert {record["event"] for record in records} == {"denied", "attempt", "exec"}
    assert token not in str(records)
    assert "diagnostic output" not in str(records)
    assert audit.tail() == []


@pytest.mark.asyncio
async def test_approval_binds_org_server_and_operation():
    org, server = 2, uuid4()
    execute = AsyncMock()
    token = approval.mint(TOOL, approval_args(org, server, Diagnostic.UPTIME), "reviewer", "admin")
    for scope in [(3, server, Diagnostic.UPTIME),
                  (org, uuid4(), Diagnostic.UPTIME),
                  (org, server, Diagnostic.DISK_USAGE)]:
        with pytest.raises(PermissionError):
            await run_diagnostic(*scope, token, execute=execute)
    with pytest.raises(ValueError):
        await run_diagnostic(org, server, "uptime; id", token, execute=execute)
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_diagnostic_policy_can_remove_catalog_access(monkeypatch):
    from tosai.core.policy import Risk, Verdict
    from tosai.servers import cloud_operations

    monkeypatch.setattr(
        cloud_operations, "classify_command", lambda _: Verdict(Risk.DENIED, "disabled")
    )
    org, server, operation = 2, uuid4(), Diagnostic.UPTIME
    token = approval.mint(TOOL, approval_args(org, server, operation), "reviewer", "admin")
    execute = AsyncMock()

    with pytest.raises(PermissionError, match="read-only by policy"):
        await run_diagnostic(org, server, operation, token, execute=execute)
    execute.assert_not_awaited()
    assert audit.verify(org_id=org) == (True, 1, "chain intact")


@pytest.mark.asyncio
@pytest.mark.parametrize("operation,service,argv", [
    ("service_status", "nginx.service", ("systemctl", "status", "--no-pager", "--", "nginx.service")),
    ("service_logs", "worker@1.service", ("journalctl", "--no-pager", "-n", "200", "-u", "worker@1.service")),
    ("memory_usage", None, ("free", "-m")),
    ("process_snapshot", None, ("top", "-bn1")),
    ("listening_sockets", None, ("ss", "-tlnp")),
])
async def test_catalog_commands(operation, service, argv):
    from tosai.servers.cloud_operations import is_diagnostic_command

    org, server = 2, uuid4()
    args = approval_args(org, server, operation, service)
    assert args["command"] == " ".join(argv)
    assert is_diagnostic_command(argv)
    assert not is_diagnostic_command((*argv, "--extra"))
    output = "\n".join(map(str, range(12)))
    executor = AsyncMock(return_value=output)
    token = approval.mint(TOOL, args, "reviewer", "operator")
    result = await run_diagnostic(org, server, operation, token, service=service, execute=executor)
    executor.assert_awaited_once_with(org, server, argv)
    assert result == ("\n".join(output.splitlines()[:10]) if operation == "process_snapshot" else output)


@pytest.mark.parametrize("service", [None, 1, "--help.service", "a*.service",
                                    "a/b.service", "a; id.service", "a.service\n", "nginx"])
def test_service_arguments_must_be_literal_units(service):
    with pytest.raises(ValueError):
        approval_args(2, uuid4(), Diagnostic.SERVICE_LOGS, service)


@pytest.mark.asyncio
async def test_service_scope_cannot_be_changed_after_approval():
    org, server = 2, uuid4()
    args = approval_args(org, server, Diagnostic.SERVICE_STATUS, "nginx.service")
    token = approval.mint(TOOL, args, "reviewer", "operator")
    executor = AsyncMock()
    with pytest.raises(PermissionError):
        await run_diagnostic(org, server, Diagnostic.SERVICE_STATUS, token,
                             service="other.service", execute=executor)
    executor.assert_not_awaited()
    with pytest.raises(ValueError):
        approval_args(org, server, Diagnostic.MEMORY_USAGE, "nginx.service")


def test_fresh_approvals_for_same_action_in_same_second_are_independent(monkeypatch):
    monkeypatch.setattr(approval.time, "time", lambda: 100.0)
    args = approval_args(2, uuid4(), Diagnostic.SERVICE_RESTART, "nginx.service")
    first, second = [approval.mint(TOOL, args, "reviewer", "admin") for _ in range(2)]
    assert approval.verify(first, TOOL, args) == ("reviewer", "admin")
    assert approval.verify(second, TOOL, args) == ("reviewer", "admin")
    with pytest.raises(PermissionError, match="already used"):
        approval.verify(first, TOOL, args)
