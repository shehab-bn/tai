"""Decode a bounded response received from the web fetch worker."""
from datetime import datetime, timezone
from html.parser import HTMLParser

from . import attachment_content

# A UTF-8 byte cap also bounds byte-fallback tokenizers.
TEXT_BYTES = 4096
HIDDEN = {"script", "style", "template", "noscript", "head"}


class ReadableText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = []
        self.parts = []
        self.size = 0

    def handle_starttag(self, tag, attrs):
        if tag in HIDDEN:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()

    def handle_data(self, data):
        if self.hidden or self.size >= TEXT_BYTES:
            return
        part = " ".join(data.split()).encode()[:TEXT_BYTES - self.size]
        if part:
            self.parts.append(part.decode(errors="ignore"))
            self.size += len(part) + 1


def extract(url: str, mime: str, body: bytes, org_id: int) -> dict:
    if mime == "application/pdf":
        _, text = attachment_content._binary(body, "PDF", len(body), org_id)
    elif mime == "text/html":
        parser = ReadableText()
        parser.feed(body.decode("utf-8", errors="replace"))
        parser.close()
        text = "\n".join(parser.parts)
    elif mime == "text/plain":
        text = body.decode("utf-8", errors="replace")
    else:
        raise ValueError("Unsupported page content type.")
    return {"url": url, "fetched_at": datetime.now(timezone.utc).isoformat(),
            "text": text.encode()[:TEXT_BYTES].decode(errors="ignore")}
