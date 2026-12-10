"""Fixed worker copied into the offline workspace container for binary uploads."""
import base64
import io
import json
import sys

MAX_PIXELS = 12_000_000
MAX_DIMENSION = 8192
MAX_PAGES = 50
MAX_TEXT = 1024 * 1024
MAX_BINARY = 10 * 1024 * 1024

IMAGE_MIMES = {
    "PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif",
}
PDF_ACTIVE = {
    "/AA", "/A", "/OpenAction", "/JavaScript", "/JS", "/EmbeddedFiles", "/EmbeddedFile",
    "/EF", "/AF", "/Launch", "/RichMedia", "/XFA", "/AcroForm", "/Filespec", "/Annots",
    "/URI", "/GoToR", "/GoToE", "/SubmitForm", "/ImportData", "/Rendition", "/Movie", "/Sound",
}


def image(raw, expected):
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(io.BytesIO(raw), formats=[expected]) as source:
        if (source.width * source.height > MAX_PIXELS
                or max(source.size) > MAX_DIMENSION):
            raise ValueError("Image dimensions exceed the upload limit.")
        try:
            source.seek(1)
        except EOFError:
            source.seek(0)
        else:
            raise ValueError("Image frame count exceeds the upload limit.")
        source.load()
        mode = "RGB" if expected == "JPEG" else "RGBA"
        clean = source.convert(mode)
        clean.info.clear()
        output = io.BytesIO()
        clean.save(output, format=expected)
        return output.getvalue()


def pdf(raw):
    from pypdf import PdfReader
    from pypdf.generic import (
        ArrayObject, DictionaryObject, IndirectObject, NameObject, StreamObject, TextStringObject,
    )

    reader = PdfReader(io.BytesIO(raw), strict=True)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs are unsupported.")
    pending = [reader.trailer]
    pending.extend(IndirectObject(n, generation, reader) for generation, objects in reader.xref.items()
                   for n in objects if n)
    pending.extend(IndirectObject(n, 0, reader) for n in reader.xref_objStm)
    seen = set()
    budget = 100_000
    strings = []
    size = 0
    while pending:
        budget -= 1
        if budget < 0:
            raise ValueError("PDF is too complex.")
        item = pending.pop()
        if isinstance(item, IndirectObject):
            key = (item.idnum, item.generation)
            if key not in seen:
                seen.add(key)
                pending.append(item.get_object())
        elif isinstance(item, DictionaryObject):
            if PDF_ACTIVE.intersection(item):
                raise ValueError("Active or embedded PDF content is unsupported.")
            if isinstance(item, StreamObject) and item.get("/Type") == "/Metadata":
                decoded = item.get_data()
                size += len(decoded)
                if size > MAX_TEXT:
                    raise ValueError("PDF text limit exceeded.")
                strings.append(decoded.decode("utf-8-sig"))
            for key, value in item.items():
                if isinstance(value, TextStringObject) and value:
                    pending.append(TextStringObject(f"{key.lstrip('/')}=x"))
                pending.append(value)
        elif isinstance(item, TextStringObject):
            size += len(item.encode("utf-8")) + 1
            if size > MAX_TEXT:
                raise ValueError("PDF text limit exceeded.")
            strings.append(str(item))
        elif isinstance(item, ArrayObject):
            pending.extend(item)
        elif isinstance(item, NameObject) and item in PDF_ACTIVE:
            raise ValueError("Active or embedded PDF content is unsupported.")
    if len(reader.pages) > MAX_PAGES:
        raise ValueError("PDF page limit exceeded.")
    text = []
    for page in reader.pages:
        part = page.extract_text() or ""
        size += len(part.encode("utf-8")) + 1
        if size > MAX_TEXT:
            raise ValueError("PDF text limit exceeded.")
        text.append(part)
    return {"text": "\n".join(text), "strings": strings}


def main():
    kind, maximum = sys.argv[1], int(sys.argv[2])
    with open("upload", "rb") as source:
        raw = source.read(MAX_BINARY + 1)
    if len(raw) > MAX_BINARY:
        raise SystemExit(2)
    try:
        if kind == "PDF":
            result = pdf(raw)
        else:
            clean = image(raw, kind)
            if len(clean) > maximum:
                raise ValueError("Re-encoded image exceeds the file limit.")
            result = {"image": base64.b64encode(clean).decode("ascii")}
    except ImportError:
        raise SystemExit(3) from None
    except Exception:
        raise SystemExit(2) from None
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
