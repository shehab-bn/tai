"""Bounded ZIP exchange for virtual files. Never extract to the host filesystem."""
import stat
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as DeflateError

MAX_FILES = 256
MAX_FILE_BYTES = 256 * 1024
MAX_ARCHIVE_BYTES = 9 * 1024 * 1024
RESERVED_NAMES = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {
    prefix + digit for prefix in ("com", "lpt") for digit in "123456789¹²³"
}


def valid_path(path: str) -> str:
    parts = path.split("/")
    if (
        len(path.encode("utf-8")) > 240
        or any(not part or part in {".", ".."} or part.endswith((".", " "))
               or part.split(".", 1)[0].rstrip().lower() in RESERVED_NAMES for part in parts)
        or any(ord(char) < 32 or char in '\\:<>"|?*' for char in path)
    ):
        raise ValueError("Invalid workspace file path.")
    return path


def unpack(data: bytes, quota: int) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    names: set[str] = set()
    total = 0
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES:
                raise ValueError("Too many ZIP entries.")
            for entry in entries:
                directory = entry.is_dir()
                path = valid_path(entry.orig_filename.removesuffix("/") if directory else entry.orig_filename)
                kind = stat.S_IFMT(entry.external_attr >> 16)
                if kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG) or entry.flag_bits & 1:
                    raise ValueError("ZIP entries must be unencrypted regular files or directories.")
                if path.casefold() in names:
                    raise ValueError("Duplicate ZIP entry.")
                names.add(path.casefold())
                if directory:
                    if entry.file_size:
                        raise ValueError("Invalid ZIP directory.")
                    continue
                if entry.compress_type not in (ZIP_DEFLATED, ZIP_STORED):
                    raise ValueError("Unsupported ZIP compression method.")
                if entry.file_size > min(MAX_FILE_BYTES, quota - total):
                    raise ValueError("ZIP exceeds workspace storage limits.")
                with archive.open(entry) as source:
                    content = source.read(min(MAX_FILE_BYTES, quota - total) + 1)
                total += len(content)
                if total > quota or len(content) > MAX_FILE_BYTES:
                    raise ValueError("ZIP exceeds workspace storage limits.")
                files[path] = content
    except (BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError, DeflateError) as exc:
        raise ValueError("Invalid or unsupported ZIP archive.") from exc
    validate_tree(files)
    return files


def validate_tree(files) -> None:
    names = {path.casefold() for path in files}
    if len(names) != len(files):
        raise ValueError("File paths differ only by case.")
    for path in names:
        parts = path.split("/")
        if any("/".join(parts[:i]) in names for i in range(1, len(parts))):
            raise ValueError("A file cannot also be a directory.")


def pack(files) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_STORED) as archive:
        for path, content in sorted(files.items()):
            archive.writestr(path, content)
    return buffer.getvalue()
