"""Official Gemini API search grounding. Transport is supplied by the caller."""
import json
from contextlib import closing
from typing import Protocol

from cryptography.fernet import InvalidToken
from starlette.concurrency import run_in_threadpool

from tosai.core import spend
from tosai.core.tenancy import connect

from .fallback import Breakers, failure
from .model_catalog import KeyUnavailable, _cipher
from .web_search import SearchNotConfigured, configured

ORDERS = {"brave": ("brave",), "gemini_first": ("gemini", "brave")}
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"


class SearchRateLimited(ValueError):
    pass


class GroundingTransport(Protocol):
    def __call__(self, url: str, *, headers: dict[str, str], json: dict) -> dict: ...


def _setup(con):
    con.execute("""
        CREATE TABLE IF NOT EXISTS web_grounding_config (
            id INTEGER PRIMARY KEY CHECK(id = 1), encrypted BLOB, provider_order TEXT NOT NULL
        )
    """)


def configure(con, order, *, key=None):
    if order not in ORDERS:
        raise ValueError("Invalid search provider order.")
    _setup(con)
    encrypted = _cipher().encrypt(key.encode("ascii")) if key else None
    con.execute("""
        INSERT INTO web_grounding_config VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET provider_order=excluded.provider_order,
          encrypted=COALESCE(excluded.encrypted, web_grounding_config.encrypted)
    """, (encrypted, order))


def _load():
    with closing(connect()) as con:
        _setup(con)
        row = con.execute("SELECT encrypted, provider_order FROM web_grounding_config WHERE id=1").fetchone()
    return row or (None, "brave")


def status():
    encrypted, order = _load()
    return {"gemini_configured": encrypted is not None, "brave_configured": configured(), "order": order}


def key():
    encrypted, _ = _load()
    if encrypted is not None:
        try:
            return _cipher().decrypt(encrypted).decode("ascii")
        except (InvalidToken, KeyUnavailable):
            pass
    raise SearchNotConfigured("Gemini search is not configured.")


class GeminiSearch:
    def __init__(self, transport: GroundingTransport):
        self.transport = transport

    def search(self, query: str) -> list[dict[str, str]]:
        if not query.strip() or len(query) > 512:
            raise ValueError("Enter a search query of up to 512 characters.")
        spend.require_paid()
        reply = self.transport(
            ENDPOINT, headers={"Accept": "application/json", "x-goog-api-key": key()},
            json={
                "contents": [{"role": "user", "parts": [{"text": query}]}],
                "tools": [{"google_search": {}}],
                "generationConfig": {"maxOutputTokens": 1024},
            },
        )
        try:
            candidate = reply["candidates"][0]
            metadata = candidate["groundingMetadata"]
            parts = candidate["content"]["parts"]
            text = " ".join(part["text"][:2048] for part in parts[:5] if not part.get("thought")
                            and isinstance(part.get("text"), str))[:4096]
            if not text.strip():
                raise ValueError
            results = []
            for item in metadata["groundingChunks"][:5]:
                web = item.get("web") or {}
                if isinstance(web.get("uri"), str) and isinstance(web.get("title"), str):
                    results.append({"url": web["uri"][:2048], "title": web["title"][:256], "description": ""})
            if not results:
                raise ValueError
            results[0]["description"] = text
            return results
        except (KeyError, TypeError, IndexError, ValueError, AttributeError):
            raise ValueError("Gemini returned no usable grounded result.") from None


class OrderedSearch:
    """One search admission across providers; the caller owns quota and audit."""
    def __init__(self, *, brave, gemini):
        self.providers = {"brave": brave, "gemini": gemini}
        self.breakers = Breakers()

    def search(self, query):
        _, order = _load()
        rate_limited = False
        attempted = False
        for name in ORDERS.get(order, ()):
            provider = self.providers[name]
            if provider is None:
                continue
            lease = self.breakers.admit(name)
            if lease is None:
                attempted = True
                continue
            outcome = None
            try:
                items = provider.search(query)
                if not items:
                    raise ValueError("Empty search results.")
                outcome = "ok"
                return items
            except SearchNotConfigured:
                continue
            except spend.SpendDenied:
                raise
            except Exception as exc:
                attempted = True
                outcome = failure(exc)
                rate_limited |= outcome == "rate_limit"
            finally:
                self.breakers.finish(name, lease, outcome)
        if rate_limited:
            raise SearchRateLimited("Search provider rate limit reached. Try again shortly.")
        if attempted:
            raise ValueError("Search providers are temporarily unavailable.")
        raise SearchNotConfigured("Web search is not configured.")


    async def __call__(self, query):
        items = await run_in_threadpool(self.search, query)
        return items, len(json.dumps(items).encode())
