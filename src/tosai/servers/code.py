"""Bounded project file inspection and in-memory diff proposals."""
import difflib
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from pathspec import GitIgnoreSpec

MAX_BYTES = 512 * 1024
READ_PAGE_BYTES = 32 * 1024
MAX_SEARCH_FILES = 20_000
MAX_SEARCH_ENTRIES = 100_000
SAFE_DOTFILES = {".gitignore", ".editorconfig", ".env.example"}
MAX_ENTRIES = 512
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def parts(path):
    names = path.split("/")
    for index, name in enumerate(names):
        lower = name.casefold()
        safe_hidden = (name == ".github" or
                       (name in SAFE_DOTFILES and index == len(names) - 1))
        if (not name or (name.startswith(".") and not safe_hidden) or lower == "data"
                or lower.startswith(("credentials", "id_"))
                or lower.endswith((".pem", ".key"))
                or any(ord(char) < 32 or char == "\\" for char in name)):
            raise ValueError("Invalid or protected project path.")
    return names


@contextmanager
def directory(fd, names):
    current = os.dup(fd)
    try:
        for name in names:
            if name in SAFE_DOTFILES:
                raise ValueError("Expected a project directory.")
            child = os.open(name, DIR_FLAGS, dir_fd=current)
            os.close(current)
            current = child
        yield current
    finally:
        os.close(current)


@contextmanager
def project_root(path: Path):
    if not path.is_absolute():
        raise ValueError("Project root must be absolute.")
    base = os.open("/", DIR_FLAGS)
    try:
        with directory(base, path.parts[1:]) as root:
            yield root
    finally:
        os.close(base)


def read(root, path):
    return read_parts(root, parts(path))


def read_parts(root, names):
    content = read_bytes(root, names)
    if b"\0" in content:
        raise ValueError("File is unsupported or exceeds the read limit.")
    return content.decode("utf-8")


def read_bytes(root, names):
    *parents, name = names
    with directory(root, parents) as parent:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
                raise ValueError("File is unsupported or exceeds the read limit.")
            content = stream.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("File is unsupported or exceeds the read limit.")
    return content


def entries(fd, limit=MAX_ENTRIES):
    with os.scandir(fd) as items:
        for index, item in enumerate(items):
            if index == limit:
                break
            try:
                parts(item.name)
            except ValueError:
                continue
            if item.is_dir(follow_symlinks=False) and item.name not in SAFE_DOTFILES:
                yield item.name, True
            elif item.is_file(follow_symlinks=False) and item.stat(follow_symlinks=False).st_nlink == 1:
                yield item.name, False


def ignore_patterns(get_text, prefix):
    path = f"{prefix}/.gitignore" if prefix else ".gitignore"
    try:
        return GitIgnoreSpec.from_lines(get_text(path).splitlines())
    except (FileNotFoundError, KeyError):
        return GitIgnoreSpec.from_lines([])


def ignored(path, rules):
    excluded = False
    for base, spec in rules:
        result = spec.check_file(path[len(base) + bool(base):])
        if result.include is not None:
            excluded = result.include
    return excluded


def search_paths(root, *, excluded=()):
    pending = [("", ())]
    remaining = MAX_SEARCH_ENTRIES
    count = 0
    while pending and remaining:
        prefix, inherited = pending.pop()
        remaining -= 1
        names = parts(prefix) if prefix else []
        try:
            with directory(root, names) as fd:
                local = ignore_patterns(lambda _: read_parts(fd, [".gitignore"]), prefix)
                rules = (*inherited, (prefix, local))
                for name, is_dir in entries(fd, remaining):
                    remaining -= 1
                    path = f"{prefix}/{name}" if prefix else name
                    if name.casefold() in excluded or ignored(path + ("/" if is_dir else ""), rules):
                        continue
                    if is_dir and name not in SAFE_DOTFILES:
                        pending.append((path, rules))
                    elif not is_dir:
                        yield path
                        count += 1
                        if count == MAX_SEARCH_FILES:
                            return
        except (OSError, ValueError):
            continue


def workspace_search_paths(files, get_text):
    scopes = {"": (("", ignore_patterns(get_text, "")),)}
    count = 0
    for path in files:
        try:
            names = parts(path)
            prefix = ""
            for name in names[:-1]:
                folder = f"{prefix}/{name}" if prefix else name
                if folder not in scopes:
                    rules = scopes[prefix]
                    scopes[folder] = (None if rules is None or ignored(folder + "/", rules)
                                      else (*rules, (folder, ignore_patterns(get_text, folder))))
                prefix = folder
            rules = scopes[prefix]
            if rules is not None and not ignored(path, rules):
                yield path
                count += 1
                if count == MAX_SEARCH_FILES:
                    return
        except (OSError, ValueError):
            continue


def read_page(content, start, end):
    if end is not None and end < start:
        raise ValueError("Invalid line range.")
    lines = []
    size = 0
    for number, line in enumerate(content.splitlines(keepends=True), 1):
        if number < start:
            continue
        if end is not None and number > end:
            break
        size += len(line.encode())
        if lines and size > READ_PAGE_BYTES:
            return {"content": "".join(lines), "next_line": number}
        lines.append(line)
    return {"content": "".join(lines)}


def proposal(path, before, after, *, create=False):
    if len(after.encode()) > MAX_BYTES:
        raise ValueError("Proposed file exceeds the size limit.")
    lines = difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile="/dev/null" if create else f"a/{path}", tofile=f"b/{path}",
    )
    diff = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in lines)
    if len(diff.encode()) > 3 * MAX_BYTES:
        raise ValueError("Proposed diff exceeds the size limit.")
    return {"proposal_only": True, "diff": diff}


def apply(name, args, get_text, list_paths, exists, on_proposal=None):
    path = getattr(args, "path", "")
    if path:
        parts(path)
    if name == "list_dir":
        return {"entries": list_paths(path)}
    if name == "search":
        matches = []
        for candidate in list_paths("", recursive=True):
            try:
                lines = get_text(candidate).splitlines()
            except (ValueError, OSError):
                continue
            for index, line in enumerate(lines, 1):
                if args.query in line:
                    matches.append({"path": candidate, "line": index, "text": line[:256]})
                    if len(matches) == 40:
                        return {"matches": matches}
        return {"matches": matches}
    def propose(before, after):
        result = proposal(path, before or "", after, create=before is None)
        if on_proposal is not None:
            on_proposal(before, after)
        return result

    if name == "write_file":
        if exists(path):
            raise ValueError("File already exists.")
        return propose(None, args.content)
    content = get_text(path)
    if name == "read_file":
        return read_page(content, args.start, args.end)
    first = content.find(args.old)
    if first < 0 or content.find(args.old, first + 1) >= 0:
        raise ValueError("Old text must match exactly once.")
    return propose(content, content.replace(args.old, args.new, 1))
