"""Bound dataset parsing before sending user files to the analysis image."""
import csv
import io
import re
import zipfile
from pathlib import PurePosixPath
from xml.etree import ElementTree

MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLUMNS = 256
MAX_MEMBERS = 256


def _xml(raw):
    # Only accept UTF-8 XML so declarations cannot bypass the markup check.
    text = raw.decode("utf-8-sig")
    if "<!" in text:
        raise ValueError("Unsupported spreadsheet XML declarations.")
    return ElementTree.fromstring(text)


def validate_dataset(name: str, raw: bytes, *, scan=None) -> str:
    """Return the accepted extension, or reject an unsafe or oversized dataset."""
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Dataset exceeds the analysis file size limit or is empty.")
    suffix = PurePosixPath(name).suffix.lower()
    try:
        if suffix == ".csv":
            for index, row in enumerate(csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)):
                if index >= MAX_ROWS or len(row) > MAX_COLUMNS:
                    raise ValueError("Dataset exceeds the analysis row or column limit.")
        elif suffix == ".xlsx":
            _validate_workbook(raw, scan)
        else:
            raise ValueError("Analysis accepts CSV and XLSX datasets only.")
    except (csv.Error, UnicodeError, zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("Dataset could not be validated.") from exc
    return suffix


def _validate_workbook(raw, scan):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        names = {member.filename for member in members}
        if (len(members) > MAX_MEMBERS or len(names) != len(members)
                or sum(member.file_size for member in members) > MAX_BYTES
                or not {"[Content_Types].xml", "xl/workbook.xml"} <= names):
            raise ValueError("Invalid or oversized XLSX archive.")
        rows = 0
        for member in members:
            name = member.filename.lower()
            if (name.startswith("/") or "\\" in name or ".." in name.split("/")
                    or member.flag_bits & 1 or not name.endswith((".xml", ".rels"))
                    or any(part in name for part in ("externallink", "vbaproject", "embeddings", "macrosheet"))):
                raise ValueError("Unsupported XLSX archive member.")
            with archive.open(member) as source:
                payload = source.read(member.file_size + 1)
            if len(payload) != member.file_size:
                raise ValueError("Invalid XLSX archive size.")
            root = _xml(payload)
            if scan is not None:
                scan("\n".join(root.itertext()))
            for element in root.iter():
                tag = element.tag.rsplit("}", 1)[-1]
                if scan is not None:
                    for value in element.attrib.values():
                        scan(value)
                target = element.get("Target", "").strip()
                if (element.get("TargetMode", "").strip().casefold() == "external"
                        or (tag == "Relationship" and (":" in target or target.startswith("//") or "\\" in target))
                        or any(marker in element.get("ContentType", "").casefold()
                               for marker in ("macroenabled", "vbaproject", "externallink"))):
                    raise ValueError("XLSX macros and external links are unsupported.")
                if tag in {"f", "formula", "formula1", "formula2", "definedName"}:
                    raise ValueError("Spreadsheet formulas and named ranges are unsupported.")
                if name.startswith("xl/worksheets/") and tag == "row":
                    rows += 1
                    if rows > MAX_ROWS or len(element) > MAX_COLUMNS or int(element.get("r", "1")) > MAX_ROWS:
                        raise ValueError("Dataset exceeds the analysis row or column limit.")
                if name.startswith("xl/worksheets/") and tag in {"c", "dimension"}:
                    for ref in element.get("r", element.get("ref", "A1")).split(":"):
                        match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", ref)
                        if not match:
                            raise ValueError("Invalid XLSX cell reference.")
                        column = 0
                        for letter in match[1]:
                            column = column * 26 + ord(letter) - ord("A") + 1
                        if column > MAX_COLUMNS or int(match[2]) > MAX_ROWS:
                            raise ValueError("Dataset exceeds the analysis row or column limit.")
