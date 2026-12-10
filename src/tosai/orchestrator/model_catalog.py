"""Platform-wide provider configuration and ordered model routes."""
from contextlib import contextmanager, closing
import json
import os
from threading import Lock
from typing import Annotated, Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from tosai.core.settings import load_yaml
from tosai.core.tenancy import connect

PREFIX = "route:"
PROVIDERS = {
    "openai": "openai",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "openrouter": "openrouter",
    "compatible": "openai",
    "ollama": "ollama_chat",
    "vllm": "hosted_vllm",
}
OFFICIAL_ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "openrouter": "https://openrouter.ai/api/v1",
}
Name = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")]


class Provider(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["openai", "anthropic", "gemini", "openrouter", "compatible", "ollama", "vllm"]
    base_url: str = Field(default="", max_length=512)
    api_key: SecretStr | None = None
    enabled: bool = True
    input_cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    output_cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    max_concurrent: int = Field(default=4, ge=1, le=100)
    health_model: "ModelName | None" = None

    @model_validator(mode="after")
    def validate_endpoint(self):
        if self.kind in ("compatible", "ollama", "vllm"):
            url = urlsplit(self.base_url)
            if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                    or url.query or url.fragment or any(ch.isspace() for ch in self.base_url)):
                raise ValueError("Enter an HTTP(S) base URL without credentials, query, or fragment")
            if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
                raise ValueError("Use HTTPS for non-loopback endpoints")
        elif self.base_url:
            raise ValueError("Official providers use their default endpoint")
        if self.api_key is not None:
            key = self.api_key.get_secret_value()
            if not 1 <= len(key) <= 4096 or any(ch.isspace() for ch in key):
                raise ValueError("Invalid API key")
        return self


ModelName = Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[a-zA-Z0-9_:.\-/]+$")]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Name
    model: ModelName
    timeout: int = Field(default=60, ge=1, le=300)
    retries: int = Field(default=0, ge=0, le=3)
    tools: bool = False
    vision: bool = False
    pdf_native: bool = False
    max_images: int = Field(default=0, ge=0, le=5)
    context_tokens: int = Field(default=128_000, ge=1024, le=10_000_000)


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    steps: list[Step] = Field(min_length=1, max_length=12)


class KeyUnavailable(RuntimeError):
    pass


def _cipher() -> Fernet:
    try:
        return Fernet(os.environ["TOSAI_PROVIDER_MASTER_KEY"].encode("ascii"))
    except (KeyError, ValueError):
        raise KeyUnavailable("Provider master key is unavailable") from None


@contextmanager
def _db():
    with closing(connect()) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS ai_providers (
            name TEXT PRIMARY KEY, config TEXT NOT NULL, ciphertext BLOB, hint TEXT
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS ai_routes (
            name TEXT PRIMARY KEY, config TEXT NOT NULL
        )""")
        seed = load_yaml("models.yaml").get("managed_seed")
        if seed and not con.execute("SELECT 1 FROM ai_routes LIMIT 1").fetchone():
            provider = Provider.model_validate(seed["provider"])
            route = Route.model_validate(seed["route"])
            con.execute("INSERT OR IGNORE INTO ai_providers VALUES ('local', ?, NULL, NULL)",
                        (provider.model_dump_json(exclude={"api_key"}),))
            con.execute("INSERT OR IGNORE INTO ai_routes VALUES ('local', ?)", (route.model_dump_json(),))
            con.commit()
        if (seed and not con.execute("SELECT 1 FROM ai_routes WHERE name='code'").fetchone()
                and con.execute("SELECT 1 FROM ai_providers WHERE name='local'").fetchone()):
            code = Route.model_validate({**seed["route"], "label": "Code"})
            con.execute("INSERT OR IGNORE INTO ai_routes VALUES ('code', ?)", (code.model_dump_json(),))
            con.commit()
        yield con


def providers() -> list[dict]:
    with _db() as con:
        return [dict(name=name, key_hint=hint, **json.loads(config)) for name, config, hint in
                con.execute("SELECT name, config, hint FROM ai_providers ORDER BY name")]


def routes() -> list[dict]:
    with _db() as con:
        return [dict(name=name, **json.loads(config)) for name, config in
                con.execute("SELECT name, config FROM ai_routes ORDER BY name")]


def save_provider(name: str, provider: Provider) -> tuple[dict | None, dict]:
    config = provider.model_dump(exclude={"api_key"})
    from . import provider_keys

    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        provider_keys.setup(con)
        row = con.execute("SELECT config, ciphertext, hint FROM ai_providers WHERE name=?", (name,)).fetchone()
        before = dict(name=name, **json.loads(row[0])) if row else None
        ciphertext, hint = row[1:] if row else (None, None)
        if before and any(before[field] != config[field] for field in ("kind", "base_url")):
            if con.execute("SELECT 1 FROM ai_key_pools WHERE provider=?", (name,)).fetchone():
                raise ValueError("Create a new provider when changing a pooled endpoint")
            if ciphertext and provider.api_key is None:
                raise ValueError("Enter a new API key when changing the provider endpoint")
        if provider.api_key is not None:
            key = provider.api_key.get_secret_value()
            ciphertext = _cipher().encrypt(key.encode())
            hint = key[-4:] if len(key) > 4 else None
        if provider.kind not in ("ollama", "vllm") and not ciphertext:
            raise ValueError("An API key is required")
        con.execute("""INSERT INTO ai_providers VALUES (?, ?, ?, ?)
                       ON CONFLICT(name) DO UPDATE SET config=excluded.config,
                           ciphertext=excluded.ciphertext, hint=excluded.hint""",
                    (name, json.dumps(config), ciphertext, hint))
    return before, dict(name=name, key_hint=hint, **config)


def save_route(name: str, route: Route) -> tuple[dict | None, dict]:
    config = route.model_dump()
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        known = {row[0] for row in con.execute("SELECT name FROM ai_providers")}
        if any(step.provider not in known for step in route.steps):
            raise ValueError("Every route step must reference a saved provider")
        row = con.execute("SELECT config FROM ai_routes WHERE name=?", (name,)).fetchone()
        con.execute("INSERT OR REPLACE INTO ai_routes VALUES (?, ?)", (name, json.dumps(config)))
    return (dict(name=name, **json.loads(row[0])) if row else None), dict(name=name, **config)


def available_routes() -> list[dict]:
    enabled = {provider["name"] for provider in providers() if provider["enabled"]}
    return [{"profile": PREFIX + route["name"], "label": route["label"],
             **({"vision": True} if any(step["provider"] in enabled and step.get("vision") is True
                                        and step.get("max_images", 0) > 0 for step in route["steps"]) else {})}
            for route in routes()
            if route["enabled"] and any(step["provider"] in enabled for step in route["steps"])]


_active: dict[str, int] = {}
_active_lock = Lock()


class ProviderBusy(RuntimeError):
    pass


@contextmanager
def reserve(name: str, limit: int):
    with _active_lock:
        count = _active.get(name, 0)
        if count >= limit:
            raise ProviderBusy("Provider concurrency limit reached")
        _active[name] = count + 1
    try:
        yield
    finally:
        with _active_lock:
            _active[name] -= 1
            if _active[name] == 0:
                del _active[name]


def _entry(step: Step, config: dict, ciphertext: bytes | None) -> dict:
    key = "local-no-key"
    if ciphertext:
        try:
            key = _cipher().decrypt(ciphertext).decode()
        except InvalidToken:
            raise KeyUnavailable("Provider key cannot be decrypted") from None
    kind = config["kind"]
    entry = {"model": f"{PROVIDERS[kind]}/{step.model}", "api_key": key,
             "timeout": step.timeout, "num_retries": step.retries}
    entry["api_base"] = config["base_url"] or OFFICIAL_ENDPOINTS[kind]
    entry["provider_name"] = step.provider
    entry["from_catalog"] = True
    entry["local_provider"] = kind in {"ollama", "vllm"}
    entry["max_concurrent"] = config["max_concurrent"]
    entry.update(context_tokens=step.context_tokens, input_cost=config["input_cost"], output_cost=config["output_cost"])
    entry.update(vision=step.vision, pdf_native=step.pdf_native, max_images=step.max_images)
    return entry


def probe_entry(name: str, model: str, credential_id=None) -> dict:
    from . import provider_keys

    step = Step(provider=name, model=model, timeout=15)
    with _db() as con:
        row = con.execute("SELECT config, ciphertext FROM ai_providers WHERE name=?", (name,)).fetchone()
        if row:
            config = json.loads(row[0])
            if config["enabled"]:
                entries = provider_keys.entries(con, step, config, row[1], selected=credential_id)
                if entries:
                    return entries[0]
    raise KeyError(name)


def route_entries(name: str, *, tools: bool) -> list[dict]:
    from . import provider_keys

    with _db() as con:
        con.execute("BEGIN")
        row = con.execute("SELECT config FROM ai_routes WHERE name=?", (name,)).fetchone()
        if row is None:
            return []
        route = Route.model_validate_json(row[0])
        if not route.enabled:
            return []
        entries = []
        for step in route.steps:
            if tools and not step.tools:
                continue
            provider = con.execute("SELECT config, ciphertext FROM ai_providers WHERE name=?", (step.provider,)).fetchone()
            if provider is not None:
                config, ciphertext = json.loads(provider[0]), provider[1]
                if config["enabled"]:
                    try:
                        entries.extend(provider_keys.entries(con, step, config, ciphertext))
                    except KeyUnavailable:
                        # Never send a request using an unavailable credential.
                        continue
        return entries
