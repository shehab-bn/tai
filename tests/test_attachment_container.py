"""Opt-in upload API coverage using a preloaded, pinned sandbox image."""
import base64
import os
from contextlib import closing

import pytest

from test_attachments import clients, upload
from tosai.core import tenancy
from tosai.orchestrator import attachment_content as content


def _sample_pdf(info=b"(synthetic document)"):
    text = b"BT /F1 12 Tf 10 20 Td (Synthetic page text) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream",
        b"<< /Title " + info + b" >>",
    ]
    raw = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(raw))
        raw += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(raw)
    raw += b"xref\n0 7\n0000000000 65535 f \n"
    raw += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return raw + b"trailer\n<< /Size 7 /Root 1 0 R /Info 6 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref


@pytest.mark.skipif(not os.environ.get("TOSAI_TEST_ATTACHMENT_CONTAINER"), reason="requires an offline pinned Docker image")
@pytest.mark.parametrize("fmt", ["GIF", "PDF"])
def test_upload_through_pinned_container(clients, fmt, monkeypatch):
    mode = os.environ.get("TOSAI_TEST_ATTACHMENT_CONTAINER")
    assert mode in {"parsers", "missing-parsers"}
    assert content.workspace_runner.configuration() is not None
    client, url, (alice, _, _), _, _ = clients
    results = []
    execute = content.workspace_runner.execute

    def record_result(*args, **kwargs):
        result = execute(*args, **kwargs)
        results.append(result)
        return result

    monkeypatch.setattr(content.workspace_runner, "execute", record_result)
    raw = (_sample_pdf() if fmt == "PDF" else
           base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
           + b"synthetic trailer")
    response = upload(client, url, alice, ("fixture." + fmt.lower(), raw))
    if mode == "missing-parsers":
        assert [result.get("exit_code") for result in results] == [3]
        assert response.status_code == 503, response.text
        assert response.json()["detail"].startswith("Attachment parser unavailable")
        with closing(tenancy.connect()) as con:
            assert con.execute("SELECT COUNT(*) FROM chat_attachments").fetchone() == (0,)
            assert con.execute("SELECT COUNT(*) FROM workspace_runs").fetchone() == (0,)
        return
    assert response.status_code == 201, response.text
    item, = response.json()
    downloaded = client.get(url + "/attachments/" + item["id"], headers=alice).content
    if fmt == "GIF":
        assert content.sniff(downloaded) == "GIF" and b"synthetic trailer" not in downloaded
    else:
        from tosai.orchestrator.attachment_store import cipher
        assert downloaded == raw
        with closing(tenancy.connect()) as con:
            extracted, = con.execute("SELECT extracted FROM chat_attachment_blobs").fetchone()
        assert cipher().decrypt(extracted) == b"Synthetic page text"
        # UTF-16 PDF metadata represented as hex bypasses the raw-byte check.
        title = ("\ufeffexport API_KEY=fixture-private-value").encode("utf-16-be")
        blocked = upload(client, url, alice, ("metadata.pdf", _sample_pdf(b"<" + title.hex().encode() + b">")))
        assert blocked.status_code == 422
        assert "credentials" in blocked.json()["detail"]
