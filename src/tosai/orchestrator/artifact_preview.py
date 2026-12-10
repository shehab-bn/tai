"""Render an inert subset of HTML, SVG and Mermaid for the artifact iframe."""
import html
import re
from html.parser import HTMLParser

HTML_TAGS = set("h1 h2 h3 h4 p div span section article main header footer b strong i em ul ol li pre code blockquote br hr table thead tbody tr th td".split())
SVG_TAGS = set("svg g rect circle ellipse line polyline polygon path text title desc".split())
SVG_ATTRS = set("width height x y x1 y1 x2 y2 cx cy r rx ry d points viewbox fill stroke stroke-width".split())
SVG_VALUE = re.compile(r"[-+#.a-zA-Z0-9,\s]{1,512}")
CSP = "default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'; img-src data:"


class StaticMarkup(HTMLParser):
    def __init__(self, kind):
        super().__init__(convert_charrefs=True)
        self.svg = kind == "svg"
        self.parts = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in (SVG_TAGS if self.svg else HTML_TAGS):
            return
        safe = "".join(
            f' {"viewBox" if key == "viewbox" else key}="{html.escape(value, quote=True)}"'
            for key, value in attrs if self.svg and key in SVG_ATTRS and value and SVG_VALUE.fullmatch(value)
        )
        self.parts.append(f"<{tag}{safe}>")
        if tag not in {"br", "hr"}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1] == tag:
            self.parts.append(f"</{self.stack.pop()}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        self.parts.append(html.escape(data))

    def finish(self):
        return "".join(self.parts + [f"</{tag}>" for tag in reversed(self.stack)])


def mermaid_preview(source):
    """Render a bounded flowchart edge list without a JavaScript engine."""
    edges = []
    for line in source.splitlines():
        if line.strip() in {"graph TD", "graph LR", "flowchart TD", "flowchart LR"}:
            continue
        if not line.strip():
            continue
        edge = re.fullmatch(r"\s*([\w-]{1,40})\s*-->\s*([\w-]{1,40})\s*;?\s*", line)
        if not edge or len(edges) >= 20:
            return "<p>This diagram uses unsupported syntax. View its source in Code.</p>"
        edges.append(edge.groups())
    height = len(edges) * 32 + 16
    parts = [f'<svg viewBox="0 0 700 {height}" role="img" aria-label="Flowchart edges">']
    for index, (left, right) in enumerate(edges):
        label = html.escape(f"{left} → {right}")
        parts.append(f'<text x="8" y="{32 * index + 24}" font-size="18">{label}</text>')
    return "".join(parts) + "</svg>"


def document(kind, source):
    if kind == "mermaid":
        body = mermaid_preview(source)
    elif kind in {"html", "svg"}:
        parser = StaticMarkup(kind)
        parser.feed(source)
        parser.close()
        body = parser.finish()
    else:
        body = f"<pre>{html.escape(source)}</pre>"
    return (f'<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}">'
            '<style>body{font:16px system-ui;margin:16px}pre{white-space:pre-wrap}svg{max-width:100%}</style>'
            + body)
