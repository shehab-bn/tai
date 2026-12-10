"""Official web search provider adapter and encrypted platform credential."""
from contextlib import closing
from typing import Protocol
from urllib.parse import urlencode

from cryptography.fernet import InvalidToken

from tosai.core import spend
from tosai.core.tenancy import connect

from .model_catalog import KeyUnavailable, _cipher


class SearchNotConfigured(ValueError):
    pass


class SearchTransport(Protocol):
    def __call__(self, url: str, *, headers: dict[str, str]) -> dict: ...


class SearchProvider(Protocol):
    def search(self, query: str) -> list[dict[str, str]]: ...


def _setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS web_search_key (
        id INTEGER PRIMARY KEY CHECK(id = 1), encrypted BLOB NOT NULL)""")


def configured() -> bool:
    with closing(connect()) as con:
        _setup(con)
        return con.execute("SELECT 1 FROM web_search_key").fetchone() is not None


def save_key(con, key: str):
    encrypted = _cipher().encrypt(key.encode("ascii"))
    _setup(con)
    con.execute("INSERT OR REPLACE INTO web_search_key VALUES (1, ?)", (encrypted,))


def _key() -> str:
    with closing(connect()) as con:
        _setup(con)
        row = con.execute("SELECT encrypted FROM web_search_key").fetchone()
    if row is not None:
        try:
            return _cipher().decrypt(row[0]).decode("ascii")
        except (InvalidToken, KeyUnavailable):
            pass
    raise SearchNotConfigured("Web search is not configured.")


class BraveSearch:
    def __init__(self, transport: SearchTransport):
        self.transport = transport

    def search(self, query: str) -> list[dict[str, str]]:
        if not query.strip() or len(query) > 512:
            raise ValueError("Enter a search query of up to 512 characters.")
        spend.require_paid()
        params = urlencode({"q": query, "count": 5})
        result = self.transport(
            "https://api.search.brave.com/res/v1/web/search?" + params,
            headers={"Accept": "application/json", "X-Subscription-Token": _key()},
        )
        return [
            {field: item[field][:2048] for field in ("url", "title", "description")}
            for item in result.get("web", {}).get("results", [])[:5]
            if isinstance(item, dict) and all(
                isinstance(item.get(field), str) for field in ("url", "title", "description")
            )
        ]
