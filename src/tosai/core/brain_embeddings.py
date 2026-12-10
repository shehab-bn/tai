"""Bounded OpenAI embeddings for the organization knowledge index."""
from collections.abc import Sequence
from typing import Protocol

from tosai.core import spend
from tosai.core.brain_knowledge import _DIMENSIONS, _MAX_CHUNK_BYTES, _normalized

_ENDPOINT = "https://api.openai.com/v1/embeddings"
_BATCH_SIZE = 16


class EmbeddingTransport(Protocol):
    def __call__(self, url: str, *, headers: dict[str, str], json: dict) -> dict: ...


def embed(transport: EmbeddingTransport, key: str, texts: Sequence[str]) -> list[list[float]]:
    if not key:
        raise ValueError("Knowledge embeddings are not configured.")
    if isinstance(texts, str) or not 1 <= len(texts) <= _BATCH_SIZE or any(
        not isinstance(text, str) or not 1 <= len(text.encode()) <= _MAX_CHUNK_BYTES
        for text in texts
    ):
        raise ValueError("Invalid knowledge embedding input.")
    spend.require_paid()
    try:
        response = transport(
            _ENDPOINT,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            json={"model": "text-embedding-3-small", "dimensions": _DIMENSIONS, "input": list(texts)},
        )
        rows = response["data"]
        if not isinstance(rows, list) or len(rows) != len(texts):
            raise ValueError
        vectors = {}
        for row in rows:
            index, vector = row["index"], row["embedding"]
            if type(index) is not int or not 0 <= index < len(texts) or index in vectors:
                raise ValueError
            if not isinstance(vector, list) or any(type(item) not in (int, float) for item in vector):
                raise ValueError
            vectors[index] = _normalized(vector)
        return [vectors[index] for index in range(len(texts))]
    except Exception:
        # Provider errors can include credentials or source text.
        raise ValueError("Knowledge embeddings are temporarily unavailable.") from None
