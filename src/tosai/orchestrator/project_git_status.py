"""Return tracked path names without Git patches or blob reads."""
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from tosai.servers import code

HISTORY = "For edit details, use this chat's Changes history."
MAX_METADATA = 8 * 1024 * 1024
MAX_WORKTREE_BYTES = 64 * 1024 * 1024
OBJECT_DIR = re.compile(r"[0-9a-f]{2}|pack")
PROFILE = """(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (literal "/dev/null"))
(deny file-read-data (subpath "/Users") (subpath "/Volumes")
    (subpath "/private/tmp") (subpath "/private/var/folders") (subpath (param "PROJECT")))
(allow file-read-data (subpath (param "META")) (subpath (param "OBJECTS")))
"""


def _read_index(git):
    fd = os.open("index", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=git)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_METADATA:
            raise ValueError("Unsupported Git index.")
        index = stream.read(MAX_METADATA + 1)
    if len(index) > MAX_METADATA:
        raise ValueError("Unsupported Git index.")
    return index


def _metadata(root, scratch, folder):
    # Supply only the metadata needed by the plumbing commands. In particular,
    # Git never loads project config, hooks, worktree attributes or alternates.
    with code.directory(root, [".git"]) as git:
        head = code.read_bytes(git, ["HEAD"]).strip()
        names = []
        (scratch / "index").write_bytes(_read_index(git))
        if head.startswith(b"ref: refs/heads/"):
            ref = head[5:].decode().split("/")
            if not all(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part) for part in ref):
                raise ValueError("Unsupported Git reference.")
            names += [ref, ["packed-refs"]]
        elif not re.fullmatch(rb"[0-9a-f]{40}", head):
            raise ValueError("Unsupported Git HEAD.")
        (scratch / "HEAD").write_bytes(head + b"\n")
        for parts in names:
            try:
                content = code.read_bytes(git, parts)
            except FileNotFoundError:
                continue
            target = scratch.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        (scratch / "refs").mkdir(exist_ok=True)
        (scratch / "objects").mkdir()
        with code.directory(git, ["objects"]) as objects:
            for entry in os.listdir(objects):
                if OBJECT_DIR.fullmatch(entry):
                    with code.directory(objects, [entry]):
                        (scratch / "objects" / entry).symlink_to(
                            folder / ".git" / "objects" / entry, target_is_directory=True)


def _records(raw, *, index):
    result = {}
    for record in raw.split(b"\0")[:-1]:
        meta, name = record.split(b"\t", 1)
        mode, second, third = meta.decode().split()
        if index and third != "0":
            raise ValueError("Unmerged Git index.")
        result[os.fsdecode(name)] = (mode, second if index else third)
    return result


def _visible(name):
    try:
        code.parts(name)
        name.encode()
    except ValueError:
        return False
    return len(name) <= 512 and not any(part.casefold().startswith(".env") for part in name.split("/"))


def _names(root, head, index):
    added = set(index) - set(head)
    deleted = set(head) - set(index)
    result = {"added": [], "deleted": [], "changed": [], "renamed": [], "details": HISTORY}
    sources = {}
    for name in sorted(deleted):
        sources.setdefault(head[name], []).append(name)
    protected_deleted = any(not _visible(name) for name in deleted)
    protected_added = any(not _visible(name) for name in added)
    for name in sorted(added):
        candidates = sources.get(index[name], [])
        if candidates:
            source = next((entry for entry in candidates if not _visible(entry)), candidates[0])
            candidates.remove(source)
            deleted.remove(source)
            if _visible(source) and _visible(name):
                result["renamed"].append({"from": source, "to": name})
        elif _visible(name) and not protected_deleted:
            result["added"].append(name)
    result["deleted"] = sorted(name for name in deleted if _visible(name) and not protected_added)
    total_bytes = 0
    for name in sorted(index):
        if not _visible(name) or name in added or index[name][0] not in {"100644", "100755"}:
            continue
        try:
            body = code.read_bytes(root, code.parts(name))
        except FileNotFoundError:
            if not protected_added:
                result["deleted"].append(name)
            continue
        except (OSError, ValueError):
            continue
        total_bytes += len(body)
        if total_bytes > MAX_WORKTREE_BYTES:
            raise ValueError("Git status exceeds the scan limit.")
        oid = hashlib.sha1(f"blob {len(body)}\0".encode() + body, usedforsecurity=False).hexdigest()
        if index[name] != head.get(name) or oid != index[name][1]:
            result["changed"].append(name)
    if sum(len(result[key]) for key in ("added", "deleted", "changed", "renamed")) > 512:
        raise ValueError("Git status exceeds the path limit.")
    return result


def status(folder, root):
    if sys.platform != "darwin":
        raise ValueError("Git status requires the Staff macOS sandbox.")
    with tempfile.TemporaryDirectory() as temp:
        scratch = Path(temp).resolve()
        _metadata(root, scratch, folder)

        def git(*args):
            return subprocess.check_output(
                ["/usr/bin/sandbox-exec", "-p", PROFILE, "-D", f"META={scratch}",
                 "-D", f"PROJECT={folder}", "-D", f"OBJECTS={folder / '.git' / 'objects'}",
                 "/usr/bin/git", "--no-pager", f"--git-dir={scratch}", *args],
                cwd=temp, env={"HOME": temp, "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1",
                               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0",
                               "GIT_NO_REPLACE_OBJECTS": "1"},
                timeout=5, stderr=subprocess.DEVNULL,
            )

        try:
            head = _records(git("ls-tree", "-rz", "HEAD"), index=False)
            index = _records(git("ls-files", "--stage", "-z"), index=True)
        except subprocess.SubprocessError:
            raise ValueError("Git status unavailable for this repository.") from None
        return _names(root, head, index)
