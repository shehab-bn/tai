"""Run exact project checks against a guarded disposable snapshot."""
from tosai.core import plans
from tosai.core.policy import Risk, check_role
from tosai.servers import code
from tosai.servers.code_command_policy import PROJECT_CHECKS, review

from . import project_deps, projects, state, workspace_runner, workspaces
from .identity import staff_tools

STAFF_QUOTA = 32 * 1024 * 1024
HOST_DEPENDENCIES = {".venv", "node_modules"}


def _visible(path):
    try:
        if HOST_DEPENDENCIES.intersection(name.casefold() for name in code.parts(path)):
            return False
    except ValueError:
        return False
    return True


def _staff_snapshot(root):
    folder = projects._folder(root)
    code.parts(folder.as_posix().lstrip("/"))
    files = {}
    size = 0
    with code.project_root(folder) as fd:
        for path in code.search_paths(fd, excluded=HOST_DEPENDENCIES):
            content = code.read_bytes(fd, code.parts(path))
            size += len(content)
            if size > STAFF_QUOTA:
                raise ValueError("Project snapshot exceeds its storage limit.")
            files[path] = content
    return files


SANDBOX_MISSING = "Sandbox not set up. Run tosai sandbox setup on the runner host."


def invoke(owner, session, root, argv, guarded, on_output=None, *, project_id=None):
    verdict = review("run_command", argv)
    if verdict.risk == Risk.DENIED:
        return {"error": verdict.reason}
    if argv not in PROJECT_CHECKS:
        path = argv[1] if len(argv) == 2 else ""
        return guarded("read_file" if argv[0] == "cat" else "list_dir", {"path": path})
    if (denial := check_role(session.role, verdict.risk)) is not None:
        return {"error": denial.reason}
    config = workspace_runner.configuration()
    if config is None:
        return {"error": SANDBOX_MISSING}
    image = None
    if root is not None:
        if not staff_tools(owner):
            return {"error": "Local project unavailable."}
        files, quota, limit = _staff_snapshot(root), STAFF_QUOTA, 1
        if project_id is not None:
            manifest_files = project_deps.read_manifests(projects._folder(root))
            if manifest_files != project_deps.manifests(files):
                return {"error": project_deps.MISSING}
            with state._db() as con:
                try:
                    image = project_deps.selection(con, owner.org_id, project_id, config, manifest_files)
                except ValueError as error:
                    return {"error": str(error)}
    else:
        with workspaces.workspace(owner, session.id) as (con, scope, quota):
            files = {path: content for path, (_, content) in workspaces.files(con, scope).items()
                     if content is not None and _visible(path)}
            limit = plans.assigned(con, owner.org_id).workspace_concurrency
    options = {"on_output": on_output} if on_output else {}
    if image:
        options["dependency_image"] = image
    return workspace_runner.execute(files, quota, argv, org_id=owner.org_id, org_limit=limit, **options)
