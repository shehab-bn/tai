"""Manifest identity and image selection for local Staff project checks."""
import hashlib
import os
import re

from tosai.servers import code

MANIFEST = re.compile(
    r"(?:package\.json|package-lock\.json|pnpm-lock\.yaml|yarn\.lock|"
    r"pyproject\.toml|uv\.lock|requirements[A-Za-z0-9_.-]*\.txt)"
)
MISSING = "Dependencies not installed or stale. Run tosai sandbox deps PROJECT."


def manifests(files):
    return {name: body for name, body in files.items() if MANIFEST.fullmatch(name)}


def fingerprint(files):
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        digest.update(name.encode() + b"\0" + hashlib.sha256(content).digest())
    return digest.hexdigest()


def read_manifests(root):
    with code.project_root(root) as fd:
        return {name: code.read_bytes(fd, code.parts(name))
                for name in os.listdir(fd) if MANIFEST.fullmatch(name)}


def table(con):
    con.execute("""CREATE TABLE IF NOT EXISTS project_dependency_images (
        org_id INTEGER NOT NULL, project_id TEXT NOT NULL, base TEXT NOT NULL,
        socket TEXT NOT NULL, fingerprint TEXT NOT NULL, image TEXT NOT NULL,
        PRIMARY KEY (org_id, project_id)
    )""")


def selection(con, org_id, project_id, config, files):
    table(con)
    if not files and not con.execute(
        "SELECT 1 FROM project_dependency_images WHERE org_id=? AND project_id=?",
        (org_id, project_id),
    ).fetchone():
        return None
    socket, base, _ = config
    row = con.execute("""SELECT image FROM project_dependency_images
        WHERE org_id=? AND project_id=? AND base=? AND socket=? AND fingerprint=?""",
        (org_id, project_id, base, socket, fingerprint(files))).fetchone()
    if row is None or not re.fullmatch(r"sha256:[0-9a-f]{64}", row[0]):
        raise ValueError(MISSING)
    return row[0]
