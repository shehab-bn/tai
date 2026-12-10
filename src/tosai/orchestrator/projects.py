"""Project metadata and staff folder selection."""
import os
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tosai.core import plans

from . import state
from .identity import auth, staff_tools

routes = APIRouter(prefix="/projects")


def require_projects(who) -> None:
    plan = plans.current(who.org_id)
    if not staff_tools(who) and not (plan and "coding" in plan.tools):
        raise HTTPException(403, "Projects are unavailable on your organization's plan.")


def _roots() -> list[Path]:
    return [Path(root).expanduser().resolve() for root in
            os.environ.get("TOSAI_PROJECT_ROOTS", "").split(os.pathsep) if root]


def _visible(path: Path) -> bool:
    return not any(part.startswith(".") or part.casefold() == "data" for part in path.parts)


def _folder(value: str) -> Path:
    path = Path(value)
    if (not path.is_absolute() or ".." in path.parts or not _visible(path)
            or not any(path.is_relative_to(root) for root in _roots())):
        raise HTTPException(422, "Folder is outside the allowed project roots")
    try:
        resolved = path.resolve(strict=True)
        if resolved == path and path.is_dir():
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    raise HTTPException(422, "Folder is outside the allowed project roots")


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    root: str | None = Field(default=None, max_length=4096)


@routes.get("")
def list_projects(who=Depends(auth)):
    require_projects(who)
    with state._db() as con:
        state.project_tables(con)
        return [{"id": pid, "name": name, "root": root if staff_tools(who) else None}
                for pid, name, root in con.execute(
                    "SELECT id, name, root FROM api_projects WHERE org_id=? AND owner=? ORDER BY name",
                    (who.org_id, who.email),
                )]


@routes.get("/folders")
def folders(path: str | None = None, who=Depends(auth)):
    if not staff_tools(who):
        raise HTTPException(404, "Folder browser unavailable")
    if path is None:
        return [str(root) for root in _roots() if _visible(root) and root.is_dir()]
    try:
        return sorted(str(item) for item in _folder(path).iterdir()
                      if _visible(item) and not item.is_symlink() and item.is_dir())
    except OSError:
        raise HTTPException(422, "Cannot list this folder") from None


@routes.post("", status_code=201)
def create_project(body: ProjectInput, who=Depends(auth)):
    require_projects(who)
    root = None
    if body.root is not None:
        if not staff_tools(who):
            raise HTTPException(403, "Local project folders are staff-only")
        root = str(_folder(body.root))
    elif staff_tools(who):
        raise HTTPException(422, "Pick a project folder")
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Enter a project name")
    pid = uuid4().hex
    with state._db() as con:
        state.project_tables(con)
        con.execute("INSERT INTO api_projects VALUES (?, ?, ?, ?, ?)",
                    (pid, who.org_id, who.email, name, root))
    return {"id": pid, "name": name, "root": root}
