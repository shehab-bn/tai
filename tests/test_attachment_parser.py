from io import BytesIO

import pytest

from tosai.orchestrator import attachment_parser as parser


def test_image_reencode_and_limits():
    Image = pytest.importorskip("PIL.Image")
    with BytesIO() as source:
        photo = Image.new("RGB", (12, 12))
        exif = Image.Exif()
        exif[270] = "synthetic hidden metadata"
        photo.save(source, "JPEG", exif=exif)
        cleaned = parser.image(source.getvalue() + b"<script>synthetic trailer</script>", "JPEG")
    with Image.open(BytesIO(cleaned)) as photo:
        assert photo.size == (12, 12)
        assert not photo.getexif()
    assert b"synthetic" not in cleaned
    with BytesIO() as source:
        Image.new("1", (parser.MAX_DIMENSION + 1, 1)).save(source, "PNG")
        with pytest.raises(ValueError, match="dimensions"):
            parser.image(source.getvalue(), "PNG")
    with BytesIO() as source:
        Image.new("1", (4000, 4000)).save(source, "PNG")
        with pytest.raises(ValueError, match="dimensions"):
            parser.image(source.getvalue(), "PNG")
    with BytesIO() as source:
        Image.new("RGB", (12, 12)).save(source, "GIF", save_all=True, duration=50,
                                      append_images=[Image.new("RGB", (12, 12), "white")])
        with pytest.raises(ValueError, match="frame"):
            parser.image(source.getvalue(), "GIF")


@pytest.mark.parametrize("feature", ["plain", "javascript", "embedded", "pages"])
def test_pdf_parser_rejects_unsupported_features(feature):
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    for _ in range(parser.MAX_PAGES + 1 if feature == "pages" else 1):
        writer.add_blank_page(width=50, height=50)
    if feature == "javascript":
        writer.add_js("synthetic.noop()")
    if feature == "embedded":
        writer.add_attachment("note.txt", b"synthetic attachment")
    dest = BytesIO()
    writer.write(dest)
    if feature == "plain":
        assert parser.pdf(dest.getvalue())["text"] == ""
    else:
        with pytest.raises(ValueError):
            parser.pdf(dest.getvalue())


@pytest.mark.parametrize("key", ["/JS", "/EmbeddedFiles", "/Launch", "/XFA"])
def test_pdf_rejects_active_objects_before_extracting(monkeypatch, key):
    import sys
    from types import SimpleNamespace

    class Dictionary(dict):
        pass

    class Indirect:
        def __init__(self, number, generation, _reader):
            self.idnum = number
            self.generation = generation

        def get_object(self):
            return Dictionary({key: "synthetic trapped content"})

    def reader(*_args, **_kwargs):
        return SimpleNamespace(is_encrypted=False, trailer=Dictionary(), xref={0: {1: 0}}, xref_objStm={})

    monkeypatch.setitem(sys.modules, "pypdf", SimpleNamespace(PdfReader=reader))
    monkeypatch.setitem(sys.modules, "pypdf.generic", SimpleNamespace(
        ArrayObject=list, DictionaryObject=Dictionary, IndirectObject=Indirect, NameObject=str, StreamObject=type("Stream", (), {}), TextStringObject=str,
    ))
    with pytest.raises(ValueError, match="Active or embedded"):
        parser.pdf(b"synthetic PDF fixture")
