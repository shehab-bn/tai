"""Approved Staff edits, backed up in SQLite before publishing to disk."""
import json
import os
import stat
import uuid
from contextlib import contextmanager
from threading import Lock
from types import SimpleNamespace

from fastapi import HTTPException

from tosai.servers import code

from . import projects, state
from .identity import staff_tools

_lock = Lock()
_CONFLICT = "The project or file changed. Review a new diff before editing or undoing."


def _identity(info):
    return info.st_dev, info.st_ino


def _revision(info):
    return (*_identity(info), info.st_mode, info.st_mtime_ns, info.st_size, info.st_uid, info.st_gid)


def _file(parent, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except FileNotFoundError:
        return None, None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > code.MAX_BYTES
                or info.st_uid != os.geteuid() or info.st_mode & (stat.S_ISUID | stat.S_ISGID)):
            raise ValueError("Unsafe project file.")
        content = stream.read(code.MAX_BYTES + 1)
        if len(content) > code.MAX_BYTES or _revision(os.fstat(stream.fileno())) != _revision(info):
            raise ValueError("Project file changed while reading.")
        return content, _revision(info)


@contextmanager
def _target(root, path):
    folder = projects._folder(root)
    code.parts(folder.as_posix().lstrip("/"))
    *parents, name = code.parts(path)
    with code.project_root(folder) as fd, code.directory(fd, parents) as parent:
        location = (*_identity(os.fstat(fd)), *_identity(os.fstat(parent)))
        yield parent, name, location


def snapshot(root, path, before):
    with _target(root, path) as (parent, name, location):
        content, revision = _file(parent, name)
    if content != before:
        raise HTTPException(409, _CONFLICT)
    return location, revision


@contextmanager
def _staged(parent, content, revision):
    name = f".tosai-edit-{uuid.uuid4().hex}"
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            if revision is not None:
                mode, group = revision[2], revision[-1]
                if os.fstat(stream.fileno()).st_gid != group:
                    os.fchown(stream.fileno(), -1, group)
                os.fchmod(stream.fileno(), stat.S_IMODE(mode))
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            installed = _revision(os.fstat(stream.fileno()))
        yield name, installed
    finally:
        try:
            os.unlink(name, dir_fd=parent)
        except FileNotFoundError:
            pass


def _save(scope, change_id, path, before, after, location, installed):
    with state._db() as con:
        count = con.execute(
            "SELECT count(*) FROM staff_code_backups WHERE org_id=? AND chat_id=? AND project_id=?",
            scope,
        ).fetchone()[0]
        if count >= 100:
            raise HTTPException(413, "Project backup limit reached.")
        con.execute("INSERT INTO staff_code_backups VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*scope, change_id, path, before, after, json.dumps(location), json.dumps(installed)))


def _table(con):
    con.execute("""CREATE TABLE IF NOT EXISTS staff_code_backups (
        org_id INTEGER NOT NULL, chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        project_id TEXT NOT NULL, id TEXT PRIMARY KEY, path TEXT NOT NULL,
        before BLOB, after BLOB NOT NULL, location TEXT NOT NULL, installed TEXT NOT NULL
    )""")


def _check(root, path, location, expected):
    with _target(root, path) as (parent, name, current):
        if current != location or _file(parent, name) != expected:
            raise HTTPException(409, _CONFLICT)


def _apply(scope, root, change_id, change, observed):
    path, before, after = change
    location, revision = observed
    with _target(root, path) as (parent, name, current):
        if current != location or _file(parent, name) != (before, revision):
            raise HTTPException(409, _CONFLICT)
        with _staged(parent, after, revision) as (temp, installed):
            _save(scope, change_id, path, before, after, location, installed)
            _check(root, path, location, (before, revision))
            if before is None:
                os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            else:
                os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
    return path


def _undo(scope, root, change_id):
    with state._db() as con:
        row = con.execute(
            "SELECT path, before, after, location, installed FROM staff_code_backups "
            "WHERE org_id=? AND chat_id=? AND project_id=? AND id=?", (*scope, change_id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "No such project change.")
    path, before, after, location, installed = row
    location, installed = tuple(json.loads(location)), tuple(json.loads(installed))
    with _target(root, path) as (parent, name, current):
        if current != location or _file(parent, name) != (after, installed):
            raise HTTPException(409, _CONFLICT)
        if before is None:
            _check(root, path, location, (after, installed))
            os.unlink(name, dir_fd=parent)
        else:
            with _staged(parent, before, installed) as (temp, _):
                _check(root, path, location, (after, installed))
                os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
    with state._db() as con:
        con.execute("DELETE FROM staff_code_backups WHERE id=?", (change_id,))
    return path


def mutate(session, project, change_id, change=None, observed=None):
    owner = SimpleNamespace(org_id=session.org_id, email=session.user)
    if not staff_tools(owner):
        raise HTTPException(404, "No such project workspace.")
    project_id, root = project
    scope = session.org_id, session.id, project_id
    with _lock:
        with state._db() as con:
            _table(con)
        try:
            if change is None:
                return _undo(scope, root, change_id)
            return _apply(scope, root, change_id, change, observed)
        except (OSError, ValueError):
            raise HTTPException(409, _CONFLICT) from None
