"""Byte classification and validation before anything reaches attachment storage."""
import base64
import json
import re
from importlib.resources import files

from fastapi import HTTPException

from tosai.core import audit
from tosai.servers.code import parts

from . import workspace_runner
from .attachment_parser import IMAGE_MIMES, MAX_TEXT
from .workspace_archive import RESERVED_NAMES

_SECRET = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r"|\b(?:gh[pousr]_[\w]{20,}|github_pat_[\w]{20,}|AKIA[A-Z0-9]{16}|xox[baprs]-[\w-]{12,})\b"
    r"|(?i:\b(?:authorization[ \t]*:[ \t]*(?:basic|bearer)|bearer)[ \t]+[A-Za-z0-9._~+/=-]{8,})"
    r"|[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"
)
_ASSIGNMENT = re.compile(
    r"""(?:^|[{,;])[ 	]*(?:export[ 	]+|-+[ 	]+)?["']?([\w.-]{1,128})["']?[ 	]*[:=][ 	]*\S""", re.MULTILINE
)
_XML_FIELD = re.compile(r"<(?:[\w.-]+:)?([\w.-]{1,128})(?:[ \t][^<>]*)?>[ \t]*[^<>\s]")
_MARKUP = re.compile(r"<\s*(?:!doctype\s+html\b|/?(?:html|head|body|script|svg|iframe|meta|link|style|object|embed)\b)", re.I)


def _reject_secret(text):
    keys = {match[1]: "" for pattern in (_ASSIGNMENT, _XML_FIELD) for match in pattern.finditer(text)}
    if audit.redact(text) != text or _SECRET.search(text) or audit.redact(keys) != keys:
        raise HTTPException(422, "Attachment appears to contain secrets or credentials.")


def validate_name(name):
    if (not name or len(name.encode("utf-8")) > 240 or name in {".", ".."}
            or name.endswith((".", " "))
            or name.partition(".")[0].rstrip().lower() in RESERVED_NAMES
            or "/" in name or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise HTTPException(422, "Invalid attachment name.")
    try:
        parts(name)
    except ValueError:
        raise HTTPException(422, "Attachment name is protected.") from None
    _reject_secret(name)


def sniff(raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if raw.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "WEBP"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "GIF"
    if raw.startswith(b"%PDF-"):
        return "PDF"
    return "TEXT"


def _binary(raw, fmt, limit, org, *, analysis_limits=None):
    # The positional arguments below are selected from fixed formats and validated plan limits.
    worker = files(__package__).joinpath("attachment_parser.py").read_bytes()
    output_limit = (limit * 4 // 3 + 128) if fmt != "PDF" else 6 * MAX_TEXT + 128
    result = workspace_runner.execute(
        {"upload": raw, "attachment_parser.py": worker}, len(raw) + 1024 * 1024,
        (("/usr/local/bin/python", "-I", "attachment_parser.py", fmt, str(limit))
         if analysis_limits is not None else f"/usr/local/bin/python -I attachment_parser.py {fmt} {limit}"),
        org_id=org, org_limit=1, output_limit=output_limit,
        **({"analysis_limits": analysis_limits} if analysis_limits is not None else {}),
    )
    if "error" in result or result.get("exit_code") == 3:
        raise HTTPException(503, "Attachment parser unavailable. Set up the offline sandbox image.")
    if result.get("exit_code") != 0:
        raise HTTPException(422, "Invalid attachment or image/PDF safety limit exceeded.")
    try:
        value = json.loads(result["output"])
        if fmt == "PDF":
            text = value["text"]
            if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_TEXT:
                raise ValueError
            strings = value["strings"]
            if not isinstance(strings, list) or any(not isinstance(part, str) for part in strings):
                raise ValueError
            _reject_secret(text)
            for part in strings:
                _reject_secret(part)
            return raw, text
        clean = base64.b64decode(value["image"], validate=True)
        if not clean or len(clean) > limit or sniff(clean) != fmt:
            raise ValueError
        return clean, ""
    except (ValueError, TypeError, KeyError):
        raise HTTPException(422, "Invalid attachment parser result.") from None


def prepare(raw, fmt, limit, org, *, analysis_limits=None):
    if not raw:
        raise HTTPException(422, "Empty attachment.")
    if len(raw) > limit:
        raise HTTPException(413, "Attachment exceeds your plan's file limit.")
    if fmt != "TEXT":
        if fmt == "PDF":
            _reject_secret(raw.decode("latin-1"))
        if fmt == "PDF" and not raw.rstrip().endswith(b"%%EOF"):
            raise HTTPException(422, "Invalid PDF ending.")
        content, extracted = (_binary(raw, fmt, limit, org) if analysis_limits is None
                              else _binary(raw, fmt, limit, org, analysis_limits=analysis_limits))
        return content, extracted, IMAGE_MIMES.get(fmt, "application/pdf")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeError:
        raise HTTPException(422, "Unsupported attachment type. Text must be UTF-8.") from None
    if any(ord(c) < 32 and c not in "\t\n\r" for c in decoded) or _MARKUP.search(decoded):
        raise HTTPException(422, "Unsupported attachment type. HTML, SVG and binary files are refused.")
    if decoded.startswith(("MZ", "#!")):
        raise HTTPException(422, "Executable attachments are unsupported.")
    _reject_secret(decoded)
    return raw, decoded, "text/plain"
