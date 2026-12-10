"""SSH executor for the closed Cloud diagnostic catalog."""
import asyncio
import socket
from contextlib import closing

import asyncssh
from cryptography.fernet import InvalidToken

from tosai.core import plans
from tosai.core.settings import cloud_mode
from tosai.core.tenancy import STAFF_ORG, connect
from tosai.orchestrator.client_credentials import cipher, setup_credentials
from tosai.orchestrator.client_host_keys import setup_pins
from tosai.orchestrator.client_servers import setup_servers

from .client_destinations import check_destination
from .cloud_operations import RestartOutcomeUnknown, is_diagnostic_command
from .client_limits import reserve

OUTPUT_LIMIT = 64 * 1024
TIMEOUT = 10
_UNKNOWN = "Service restart outcome is unknown. Verify service status before requesting fresh approval."


def registration_for(org_id, server_id):
    if not cloud_mode() or org_id == STAFF_ORG:
        raise PermissionError("Cloud client organization required")
    with closing(connect()) as con, con:
        plan = plans.assigned(con, org_id)
        if not plan or "own-server" not in plan.tools:
            raise PermissionError("Server tools are unavailable on this plan")
        setup_servers(con)
        setup_credentials(con)
        setup_pins(con)
        row = con.execute("""SELECT server.host, server.port, server.username,
                                     pin.public_key, credentials.ciphertext
            FROM client_servers AS server
            LEFT JOIN client_host_keys AS pin
              ON pin.org_id = server.org_id AND pin.server_id = server.id AND pin.confirmed = 1
            LEFT JOIN client_server_keys AS credentials ON credentials.org_id = server.org_id
            WHERE server.org_id = ? AND server.id = ?""", (org_id, str(server_id))).fetchone()
        return plan, row


async def execute(org_id, server_id, command, *, before_restart=None):
    if not is_diagnostic_command(command, allow_restart=before_restart is not None):
        raise PermissionError("Unsupported diagnostic command")
    plan, registration = registration_for(org_id, server_id)
    if registration is None:
        raise PermissionError("Server not found")
    host, port, username, pin, ciphertext = registration
    check_destination(host)
    if pin is None or ciphertext is None:
        raise PermissionError("A confirmed host key and organization credential are required")
    try:
        client_key = asyncssh.import_private_key(cipher().decrypt(ciphertext))
        host_key = asyncssh.import_public_key(pin)
    except (InvalidToken, asyncssh.KeyImportError):
        raise PermissionError("SSH credential or host key is unavailable") from None
    def recheck_restart():
        check_destination(host)
        _, current = registration_for(org_id, server_id)
        if current != registration:
            raise PermissionError("Server registration, host key, or SSH credential changed")
        before_restart()

    with reserve(org_id, "command", plan.server_concurrency, plan.server_commands_per_hour):
        return await _run(host, port, username, client_key, host_key, command,
                          min(TIMEOUT, plan.server_timeout_seconds), min(OUTPUT_LIMIT, plan.server_output_bytes),
                          **({"before_restart": recheck_restart} if before_restart else {}))


async def _run(host, port, username, client_key, host_key, command, timeout, output_limit, *, before_restart=None):
    dispatched = False
    try:
        async with asyncio.timeout(timeout):
            async with asyncssh.connect(
                host, port, flags=socket.AI_NUMERICHOST, username=username,
                config=None, client_keys=[client_key], known_hosts=([host_key], [], []),
                agent_path=None, agent_forwarding=False, pkcs11_provider=None,
                host_based_auth=False, password_auth=False, kbdint_auth=False,
                gss_host=None, x509_trusted_certs=None, x509_trusted_cert_paths=None,
                window=output_limit,
            ) as conn:
                if before_restart is not None:
                    before_restart()
                    dispatched = True
                async with conn.create_process(
                    " ".join(command), request_pty=False, encoding=None,
                    stdin=asyncssh.DEVNULL, stderr=asyncssh.STDOUT,
                ) as process:
                    output = bytearray()
                    while chunk := await process.stdout.read(min(8192, output_limit + 1 - len(output))):
                        output.extend(chunk)
                        if len(output) > output_limit:
                            if dispatched:
                                raise RestartOutcomeUnknown(_UNKNOWN)
                            raise RuntimeError("SSH diagnostic output exceeded the limit")
                    status = (await process.wait()).returncode
                    # systemctl reports inactive and unknown units with useful diagnostic text.
                    status_report = command[:2] == ("systemctl", "status") and status in (3, 4)
                    if dispatched and (status is None or status < 0):
                        raise RestartOutcomeUnknown(_UNKNOWN)
                    if status != 0 and not status_report:
                        raise RuntimeError("SSH diagnostic failed")
                    if dispatched:
                        return "Service restart completed."
                    return output.decode("utf-8", errors="replace")
    except (asyncssh.Error, OSError, TimeoutError) as exc:
        if dispatched:
            raise RestartOutcomeUnknown(_UNKNOWN) from None
        if isinstance(exc, asyncssh.HostKeyNotVerifiable) or (
            isinstance(exc, asyncssh.KeyExchangeFailed)
            and (exc.reason == "Unable to find compatible server host key"
                 or exc.reason.startswith("no matching host key type found"))
        ):
            raise PermissionError("Server host key does not match the confirmed key") from None
        raise RuntimeError("SSH diagnostic connection failed or timed out") from None
