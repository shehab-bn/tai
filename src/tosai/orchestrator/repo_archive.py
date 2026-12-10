"""Read a bounded provider tarball into the guarded virtual workspace."""
import gzip
import tarfile
import tempfile
from zlib import error as DeflateError

from tosai.servers import code
from .workspace_archive import MAX_FILE_BYTES, MAX_FILES, valid_path, validate_tree


def unpack(source, quota):
    # Bound expanded tar metadata and padding too, including skipped files.
    remaining = quota + MAX_FILES * (MAX_FILE_BYTES + 2048)
    with tempfile.TemporaryFile() as expanded:
        try:
            with gzip.GzipFile(fileobj=source) as zipped:
                while chunk := zipped.read(min(remaining + 1, 65536)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError
                    expanded.write(chunk)
            expanded.seek(0)
            with tarfile.open(fileobj=expanded, mode="r:") as archive:
                return _entries(archive, quota)
        except (tarfile.TarError, EOFError, OSError, DeflateError) as exc:
            raise ValueError from exc


def _entries(archive, quota):
    root = None
    files = {}
    names = set()
    for count, member in enumerate(archive, 1):
        path = valid_path(member.name.rstrip("/") if member.isdir() else member.name)
        top, _, relative = path.partition("/")
        if root is None:
            root = top
        regular = member.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
        if (count > MAX_FILES or top != root or path.casefold() in names
                or member.sparse is not None or not (member.isdir() or regular)):
            raise ValueError
        names.add(path.casefold())
        if member.isdir():
            if member.size != 0:
                raise ValueError
            continue
        if not relative or not 0 <= member.size <= MAX_FILE_BYTES:
            raise ValueError
        try:
            code.parts(relative)
        except ValueError:
            continue
        quota -= member.size
        if quota < 0:
            raise ValueError
        with archive.extractfile(member) as file:
            files[relative] = file.read()
    if not files:
        raise ValueError
    validate_tree(files)
    return files
