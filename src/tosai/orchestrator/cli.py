"""`tosai` CLI — the sysadmin interface."""
from __future__ import annotations

import logging
import os
import warnings

os.environ.setdefault("FASTMCP_LOG_LEVEL", "WARNING")

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", message=".*DSA is deprecated.*")

import asyncio
import getpass
import json

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm
from rich.table import Table

from tosai.core import audit, tenancy
from tosai.core.policy import classify_command
from tosai.core.registry import load_servers
from tosai.core.settings import cloud_mode, load_dotenv

from .companion_cli import app as companion_app
from .sandbox_cli import app as sandbox_app

load_dotenv()
logging.getLogger("fastmcp").setLevel(logging.WARNING)

app = typer.Typer(help="TosAI — ops agent with human approval.", no_args_is_help=True)
con = Console()

app.add_typer(sandbox_app, name="sandbox")
app.add_typer(companion_app, name="companion")


def _local_actor() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return f"uid:{os.getuid()}"


async def _cli_approver(req):
    body = json.dumps(req.args, indent=2)[:3000]
    con.print(Panel(f"[bold]{req.tool}[/] — risk [red]{req.risk}[/]\n{req.reason}\n\n{body}",
                    title="Approval needed", border_style="yellow"))
    ok = await asyncio.to_thread(Confirm.ask, "Approve this action?", default=False)
    return ok, _local_actor()


def _print_event(ev: dict) -> None:
    t = ev["type"]
    if t == "tool_call":
        con.print(f"[dim]→ {ev['tool']} {json.dumps(ev['args'])[:200]}[/]")
    elif t == "tool_result":
        con.print(f"[dim]← {ev['tool']}{' (error)' if ev['error'] else ''}[/]")


@app.command()
def chat(
    role: str = typer.Option("viewer", help="viewer | operator | admin"),
    profile: str = typer.Option("default", help="model profile from config/models.yaml"),
    resume: str = typer.Option("", help="session id to resume"),
):
    """Interactive chat with the agent."""
    if cloud_mode():
        con.print("[red]Local staff chat is unavailable in Cloud mode.[/]")
        raise typer.Exit(1)
    from .agent import Agent, Session

    async def run():
        s = Session.load(resume) if resume else Session(user=_local_actor(), role=role, profile=profile)
        con.print(f"[bold green]TosAI[/] session {s.id} · role {s.role} · models {s.profile}. Ctrl-D to quit.")
        async with Agent(_cli_approver, _print_event) as agent:
            while True:
                try:
                    text = await asyncio.to_thread(con.input, "[bold cyan]you>[/] ")
                except (EOFError, KeyboardInterrupt):
                    break
                if not text.strip():
                    continue
                try:
                    reply = await agent.send(s, text)
                except Exception as e:  # noqa: BLE001
                    con.print(f"[red]{e}[/]")
                    continue
                con.print(Panel(reply or "(no reply)", title="tosai", border_style="green"))

    asyncio.run(run())


@app.command()
def servers():
    """List servers from the registry."""
    t = Table("id", "host", "port", "user", "role")
    for s in load_servers().values():
        t.add_row(s.id, s.host, str(s.port), s.user, s.role[:50])
    con.print(t)


@app.command()
def check(command: str):
    """Show how the policy classifies a shell command."""
    v = classify_command(command)
    con.print(f"{v.risk.name.lower()}: {v.reason}")


audit_app = typer.Typer(help="Audit log.")
app.add_typer(audit_app, name="audit")


@audit_app.command("verify")
def audit_verify():
    """Check the audit hash chain is intact."""
    ok, n, msg = audit.verify()
    con.print(f"[{'green' if ok else 'red'}]{msg}[/] ({n} records)")
    raise typer.Exit(0 if ok else 1)


@audit_app.command("tail")
def audit_tail(n: int = 20):
    """Show the last N audit records."""
    for r in audit.tail(n):
        con.print_json(json.dumps({k: v for k, v in r.items() if k not in ("prev", "hash")}))


user_app = typer.Typer(help="Dashboard users (email + password).")
app.add_typer(user_app, name="user")


def _ask_password() -> str:
    pw = getpass.getpass("Password (10+ chars): ")
    if pw != getpass.getpass("Repeat password: "):
        con.print("[red]Passwords don't match.[/]")
        raise typer.Exit(1)
    return pw


@app.command("org-add")
def org_add(name: str):
    """Create an organization and print its sign-in ID."""
    org_id = tenancy.create_org(name)
    audit.record("org_add", _local_actor(), target_org_id=org_id, name=name)
    con.print(f"Created organization {org_id}")


@user_app.command("add")
def user_add(
    email: str, role: str = typer.Option("viewer", help="viewer | operator | admin"), name: str = "",
    org_id: int = typer.Option(tenancy.STAFF_ORG, "--org-id"),
    platform_admin: bool = typer.Option(False, "--platform-admin"),
):
    """Create a user. Asks for the password (hidden)."""
    from tosai.core import users

    try:
        u = users.add_user(email, name, role, _ask_password(), org_id=org_id, platform_admin=platform_admin)
    except Exception as e:  # noqa: BLE001
        con.print(f"[red]{e}[/]")
        raise typer.Exit(1)
    audit.record("user_add", _local_actor(), org_id=u.org_id, email=u.email, role=u.role,
                 platform_admin=u.platform_admin)
    con.print(f"[green]Added {u.email} ({u.role}).[/]")


@user_app.command("passwd")
def user_passwd(email: str, org_id: int = typer.Option(tenancy.STAFF_ORG, "--org-id")):
    """Change a user's password (signs them out everywhere)."""
    from tosai.core import users

    users.set_password(email, _ask_password(), org_id=org_id)
    audit.record("user_passwd", _local_actor(), org_id=org_id, email=email)
    con.print("[green]Password changed.[/]")


@user_app.command("role")
def user_role(email: str, role: str, org_id: int = typer.Option(tenancy.STAFF_ORG, "--org-id")):
    """Change a user's role."""
    from tosai.core import users

    users.set_role(email, role, org_id=org_id)
    audit.record("user_role", _local_actor(), org_id=org_id, email=email, role=role)
    con.print(f"[green]{email} is now {role}.[/]")


@user_app.command("disable")
def user_disable(
    email: str, enable: bool = typer.Option(False, "--enable", help="re-enable instead"),
    org_id: int = typer.Option(tenancy.STAFF_ORG, "--org-id"),
):
    """Disable (or --enable) a user."""
    from tosai.core import users

    users.set_disabled(email, not enable, org_id=org_id)
    audit.record("user_disable" if not enable else "user_enable", _local_actor(), org_id=org_id, email=email)
    con.print("[green]Done.[/]")


@user_app.command("platform-admin")
def user_platform_admin(email: str, off: bool = typer.Option(False, "--off")):
    """Grant or revoke platform administration for a staff account."""
    from tosai.core import users

    email = email.strip().lower()
    try:
        previous = users.set_platform_admin(email, not off)
    except ValueError as exc:
        con.print(str(exc))
        raise typer.Exit(1) from None
    audit.record("user_platform_admin", _local_actor(), org_id=tenancy.STAFF_ORG,
                 email=email, before=previous, after=not off)
    con.print("Platform administration revoked." if off else "Platform administration granted.")


@user_app.command("list")
def user_list(org_id: int = typer.Option(tenancy.STAFF_ORG, "--org-id")):
    """List users."""
    from tosai.core import users

    t = Table("email", "name", "role", "status")
    for u in users.list_users(org_id):
        status = "disabled" if u["disabled"] else ("locked" if u["locked_until"] > __import__("time").time() else "ok")
        t.add_row(u["email"], u["name"], u["role"], status)
    con.print(t)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8090):
    """Run the HTTP API (for the web dashboard). Needs TOSAI_API_TOKENS."""
    import uvicorn

    uvicorn.run("tosai.orchestrator.api:app", host=host, port=port, access_log=False, timeout_graceful_shutdown=2)


if __name__ == "__main__":
    app()
