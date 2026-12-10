"""Local read-only workspace guard for a future signed desktop companion."""
import os
from pathlib import Path

from . import code


def _allowed(names):
    lowered = {name.casefold() for name in names}
    if any(name.startswith(".") for name in names) or lowered & {
        "appdata", "library", "browserprofiles", "chrome", "chromium", "firefox", "safari", "keychains",
    }:
        raise ValueError("Protected companion folder or file.")


class Workspace:
    def __init__(self, selected: Path):
        if not selected.is_absolute() or selected in {Path("/"), Path.home()}:
            raise ValueError("Select a specific absolute workspace folder.")
        _allowed(code.parts(selected.as_posix().lstrip("/")))
        self.root = selected
        with code.project_root(selected) as fd:
            info = os.fstat(fd)
            self.identity = (info.st_dev, info.st_ino)

    def read_text(self, relative: str):
        from tosai.orchestrator.attachment_content import _reject_secret

        names = code.parts(relative)
        _allowed(names)
        with code.project_root(self.root) as fd:
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != self.identity:
                raise ValueError("Select the workspace again after replacing its folder.")
            result = code.read_parts(fd, names)
        _reject_secret(result)
        return result
