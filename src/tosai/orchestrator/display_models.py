"""Public names for managed model tiers without disclosing backend configuration."""
from contextlib import closing
from dataclasses import dataclass
from typing import Literal
import time

from pydantic import BaseModel, ConfigDict, Field

from tosai.core import plans
from tosai.core.tenancy import connect
from . import model_catalog

PREFIX = "display:"
AUTO = PREFIX + "auto"


class Tier(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: model_catalog.Name
    label: str = Field(min_length=1, max_length=48)
    description: str = Field(default="", max_length=120)
    route: str = Field(pattern=r"^route:[a-z0-9][a-z0-9_-]{0,63}$")
    speed: int = Field(default=3, ge=1, le=5)
    chat_only: bool = False
    max_output_tokens: int = Field(default=4096, ge=128, le=65536)
    max_steps: int = Field(default=8, ge=1, le=25)
    context_budget: int = Field(default=128000, ge=2048, le=1000000)
    timeout: int = Field(default=90, ge=1, le=300)
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    requests_per_day: int = Field(default=0, ge=0, le=10000)


class DisplayModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    latest: bool = False
    enabled: bool = False
    fixed_auto_tier: model_catalog.Name | None = None
    successor: model_catalog.Name | None = None
    tiers: list[Tier] = Field(min_length=1, max_length=5)


@dataclass(frozen=True)
class Choice:
    profile: str
    label: str
    tier: Tier
    vision: bool


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS display_models (
        id TEXT PRIMARY KEY, payload TEXT NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS display_tier_usage (
        org_id INTEGER NOT NULL REFERENCES orgs(id), profile TEXT NOT NULL,
        day INTEGER NOT NULL, used INTEGER NOT NULL, PRIMARY KEY(org_id, profile, day)
    )""")


def models(con):
    setup(con)
    return [(name, DisplayModel.model_validate_json(value)) for name, value in con.execute(
        "SELECT id, payload FROM display_models ORDER BY id"
    )]


def allowed(con, org, *, code=False):
    plan = plans.assigned(con, org)
    if not plan or not getattr(plan, "display_models", False):
        return []
    live = {row["profile"]: row for row in model_catalog.available_routes()}
    return [
        (model, Choice(f"{PREFIX}{name}:{tier.id}", f"{model.label} · {tier.label}", tier,
                       live[tier.route].get("vision", False)))
        for name, model in models(con) if model.enabled
        for tier in model.tiers
        if tier.route in plan.routes and tier.route in live and not (code and tier.chat_only)
    ]


def pick(con, org, selection, *, text="", code=False):
    options = allowed(con, org, code=code)
    if selection != AUTO and not getattr(plans.assigned(con, org), "display_auto_only", False):
        match = next((choice for _, choice in options if choice.profile == selection), None)
        if match:
            return match
        _, _, reference = selection.partition(PREFIX)
        name, separator, tier = reference.partition(":")
        old = dict(models(con)).get(name)
        if separator and old and not old.enabled and old.successor:
            target = f"{PREFIX}{old.successor}:{tier}"
            return next((choice for _, choice in options if choice.profile == target), None)
        return None
    if selection != AUTO:
        return None
    latest = [(model, choice) for model, choice in options if model.latest]
    if not latest:
        return None
    model = latest[0][0]
    if model.fixed_auto_tier:
        return next((choice for _, choice in latest if choice.tier.id == model.fixed_auto_tier), None)
    target = 3 if code or len(text) > 160 else 2
    return min((choice for _, choice in latest), key=lambda choice: abs(choice.tier.speed - target))


def public_choices(org):
    with closing(connect()) as con, con:
        choices = allowed(con, org)
        if not choices:
            return []
        rows = [{"profile": choice.profile, "label": choice.label, "description": choice.tier.description,
                 "chat_only": choice.tier.chat_only, **({"vision": True} if choice.vision else {})}
                for _, choice in choices]
        if getattr(plans.assigned(con, org), "display_auto_only", False):
            rows.clear()
        if pick(con, org, AUTO):
            rows.insert(0, {"profile": AUTO, "label": "Auto"})
        return rows


def resolve(org, selection, *, text="", code=False):
    with closing(connect()) as con, con:
        return pick(con, org, selection, text=text, code=code)


def admit(con, org, choice):
    limit = choice.tier.requests_per_day
    if not limit:
        return
    setup(con)
    day = int(time.time() // 86400)
    con.execute("DELETE FROM display_tier_usage WHERE org_id=? AND day<?", (org, day - 1))
    result = con.execute("""
        INSERT INTO display_tier_usage VALUES (?, ?, ?, 1)
        ON CONFLICT(org_id, profile, day) DO UPDATE SET used=used+1 WHERE used<?
    """, (org, choice.profile, day, limit))
    if not result.rowcount:
        raise plans.QuotaExceeded("Daily model-tier limit reached.")
