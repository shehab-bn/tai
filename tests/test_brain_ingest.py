import sqlite3

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from tosai.core.brain_knowledge import initialize
from tosai.orchestrator.brain_ingest import ingest_text


def test_brain_ingest_batches_unicode_and_stores_only_after_success():
    text = "x" + "🧪" * 18000
    requests = []

    def transport(url, *, headers, json):
        requests.append(json["input"])
        return {"data": [{"index": index, "embedding": [1] + [0] * 1535}
                         for index in range(len(json["input"]))]}

    con = sqlite3.connect(":memory:")
    cipher = Fernet(Fernet.generate_key())
    source = ingest_text(con, 11, cipher, text, transport=transport, key="fixture")
    assert len(requests) == 2
    assert "".join(chunk for batch in requests for chunk in batch) == text
    assert all(len(chunk.encode()) <= 4096 for batch in requests for chunk in batch)
    rows = con.execute("SELECT * FROM brain_chunks ORDER BY 3").fetchall()
    assert all(row[:2] == (11, source) for row in rows)
    assert b"".join(cipher.decrypt(row[3]) for row in rows).decode() == text


    def unavailable(url, *, headers, json):
        if len(json["input"]) < 16:
            raise RuntimeError("provider error")
        return transport(url, headers=headers, json=json)

    with pytest.raises(ValueError, match="temporarily unavailable"):
        ingest_text(con, 12, cipher, text, transport=unavailable, key="fixture")
    assert not con.execute("SELECT 1 FROM brain_chunks WHERE org_id=12").fetchall()


def test_brain_ingest_screens_before_any_provider_call():
    def unexpected(*args, **kwargs):
        pytest.fail("screening must precede embedding")

    con = sqlite3.connect(":memory:")
    initialize(con)
    cipher = Fernet(Fernet.generate_key())
    with pytest.raises(HTTPException, match="credentials"):
        ingest_text(con, 11, cipher, "x" * 4090 + "\nexport API_KEY=synthetic-value",
                    transport=unexpected, key="fixture")
    with pytest.raises(ValueError, match="Invalid knowledge source"):
        ingest_text(con, 11, cipher, "x" * (128 * 1024 + 1),
                    transport=unexpected, key="fixture")
    assert not con.execute("SELECT 1 FROM brain_chunks").fetchall()
