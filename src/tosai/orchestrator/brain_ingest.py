"""Screen extracted knowledge text before embedding and storing it."""
import sqlite3
from collections.abc import Callable

from cryptography.fernet import Fernet

from tosai.core.brain_embeddings import EmbeddingTransport, _BATCH_SIZE, embed
from tosai.core.brain_knowledge import _MAX_CHUNK_BYTES, add_source
from tosai.orchestrator.attachment_content import _reject_secret

_MAX_SOURCE_BYTES = 128 * 1024


def ingest_text(
    con: sqlite3.Connection,
    org_id: int,
    cipher: Fernet,
    text: str,
    *,
    transport: EmbeddingTransport,
    key: str,
    on_save: Callable[[str, int], None] | None = None,
) -> str:
    raw = text.encode()
    if len(raw) > _MAX_SOURCE_BYTES or not text.strip() or "\0" in text:
        raise ValueError("Invalid knowledge source text.")
    _reject_secret(text)

    chunks = []
    start = 0
    while start < len(raw):
        end = min(start + _MAX_CHUNK_BYTES, len(raw))
        while end < len(raw) and raw[end] & 0xC0 == 0x80:
            end -= 1
        chunks.append(raw[start:end].decode())
        start = end

    vectors = []
    for offset in range(0, len(chunks), _BATCH_SIZE):
        vectors.extend(embed(transport, key, chunks[offset:offset + _BATCH_SIZE]))
    return add_source(con, org_id, cipher, list(zip(chunks, vectors, strict=True)), on_save=on_save)
