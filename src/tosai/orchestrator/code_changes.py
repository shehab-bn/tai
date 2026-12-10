"""Human-approved changes and transactional undo for project files."""
import asyncio
import json
import uuid
from types import SimpleNamespace

from fastapi import HTTPException

from tosai.core import audit
from tosai.core.policy import Risk, role_max_risk
from tosai.servers import code

from . import code_tools, project_live, project_commands, project_deps, projects, staff_changes, workspaces
from .agent import ApprovalRequest
from .workspace_archive import valid_path

TOOL = "code_apply_edit"
CHECK_TOOL = "code_project_check"
OWNER_APPROVAL_TOOLS = {TOOL, "connector_write", "run_analysis"}


def _owner(session, project_id):
    project = code_tools.project(session)
    if project != (project_id, None):
        raise HTTPException(404, "No such project workspace.")
    owner = SimpleNamespace(org_id=session.org_id, email=session.user)
    projects.require_projects(owner)
    return owner


def _current(con, scope, path):
    row = con.execute(
        "SELECT substr(content, 1, ?) FROM code_files WHERE org_id=? AND chat_id=? AND path=?",
        (code.MAX_BYTES + 1, *scope, path),
    ).fetchone()
    return row[0] if row else None


def _mutate(session, project_id, change_id, change=None):
    owner = _owner(session, project_id)
    with workspaces.workspace(owner, session.id) as (con, scope, quota):
        if change is None:
            row = con.execute(
                "SELECT path, after, before FROM code_backups WHERE org_id=? AND chat_id=? AND id=?",
                (*scope, change_id),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "No such project change.")
            path, expected, replacement = row
        else:
            path, expected, replacement = change
        code.parts(path)
        valid_path(path)
        if _current(con, scope, path) != expected:
            raise HTTPException(409, "The file changed. Review a new diff before editing or undoing.")
        if change is not None:
            (count,) = con.execute(
                "SELECT count(*) FROM code_backups WHERE org_id=? AND chat_id=?", scope,
            ).fetchone()
            if count >= 100:
                raise HTTPException(413, "Project backup limit reached. Undo earlier changes to free space.")
            con.execute("INSERT INTO code_backups VALUES (?, ?, ?, ?, ?, ?)",
                        (*scope, change_id, path, expected, replacement))
        else:
            con.execute("DELETE FROM code_backups WHERE org_id=? AND chat_id=? AND id=?",
                        (*scope, change_id))
        workspaces.edit(con, scope, quota, path, replacement)
    return path


def undo(session, change_id):
    project = code_tools.project(session)
    if project is None:
        raise HTTPException(404, "No such project workspace.")
    path = (staff_changes.mutate(session, project, change_id) if project[1] is not None
            else _mutate(session, project[0], change_id))
    audit.record("project_edit_undone", session.user, org_id=session.org_id, session=session.id,
                 project=project[0], path=path, change=change_id)
    return path


async def dispatch(session, name, args, approve, emit):
    if name == "run_command":
        loop = asyncio.get_running_loop()

        def output(chunk):
            pending = asyncio.run_coroutine_threadsafe(
                emit({"type": "project_check_output", "text": chunk}), loop,
            )
            try:
                pending.result(timeout=1)
            except TimeoutError:
                pending.cancel()
                raise RuntimeError("Project check output delivery timed out.")

        result = await project_live.run(session, args, emit, output)
        error = json.loads(result).get("error")
        if error in (project_commands.SANDBOX_MISSING, project_deps.MISSING):
            await emit({"type": "project_check_notice", "text": error})
        return result
    if name not in {"edit_file", "write_file"}:
        return await asyncio.to_thread(code_tools.invoke, session, name, args)
    project = code_tools.project(session)
    proposals = []
    result = await asyncio.to_thread(code_tools.invoke, session, name, args,
                                     lambda before, after: proposals.append((before, after)))
    if not proposals or not project:
        return result
    before, after = proposals[0]
    if "\0" in after:
        return "Project edits must contain text without NUL characters."
    if before == after:
        return "The proposed edit makes no change."
    if role_max_risk(session.role) < Risk.CHANGE:
        return "Your role cannot request project edits."
    path = args["path"]
    change = path, before.encode() if before is not None else None, after.encode()
    observed = None
    if project[1] is not None:
        try:
            observed = await asyncio.to_thread(staff_changes.snapshot, project[1], path, change[1])
        except (HTTPException, OSError, ValueError):
            return "Project file is unavailable or changed. Review a new diff."
    change_id = uuid.uuid4().hex
    request = ApprovalRequest(change_id, session.id, TOOL,
                              {"path": path, "diff": json.loads(result)["diff"]},
                              "change", "Review the proposed file change.")
    await emit({"type": "approval_needed", **request.__dict__})
    accepted, actor = await approve(request)
    audit.record("project_edit_decision", actor, org_id=session.org_id, session=session.id,
                 project=project[0], path=path, change=change_id, approved=accepted)
    if not accepted:
        return "The human declined this edit. Do not retry it."
    try:
        if project[1] is None:
            await asyncio.to_thread(_mutate, session, project[0], change_id, change)
        else:
            if code_tools.project(session) != project:
                return "Project is no longer available."
            await asyncio.to_thread(staff_changes.mutate, session, project, change_id, change, observed)
    except HTTPException as error:
        return error.detail
    audit.record("project_edit_applied", actor, org_id=session.org_id, session=session.id,
                 project=project[0], path=path, change=change_id)
    await emit({"type": "project_edit_applied", "change": change_id, "path": path})
    return "Approved change applied."
