"""Persistent plan assignments and transactional quota checks."""
from contextlib import closing
from datetime import datetime, timezone
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .tenancy import connect


class AttachmentLimits(BaseModel):
    attachment_file_bytes: int = Field(default=10 * 1024**2, ge=1, le=10 * 1024**2)
    attachment_text_bytes: int = Field(default=1024**2, ge=1, le=1024**2)
    attachment_files_per_message: int = Field(default=5, ge=1, le=5)
    attachment_chat_bytes: int = Field(default=50 * 1024**2, ge=1, le=512 * 1024**2)
    attachment_org_bytes: int = Field(default=250 * 1024**2, ge=1, le=10 * 1024**3)
    attachment_memory_images: int = Field(default=5, ge=1, le=5)
    attachment_memory_tokens: int = Field(default=32768, ge=1, le=131072)
    attachment_uploads_per_hour: int = Field(default=30, ge=1, le=1000)


DEFAULT_ATTACHMENT_LIMITS = AttachmentLimits()


class Plan(AttachmentLimits):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    routes: list[str] = Field(min_length=1, max_length=100)
    monthly_tokens: int = Field(gt=0, le=10**12)
    requests_per_minute: int = Field(gt=0, le=10000)
    max_chat_chars: int = Field(gt=0, le=10**8)
    max_users: int = Field(gt=0, le=100000)
    max_servers: int = Field(ge=0, le=100000)
    tools: set[Literal["browser", "media", "own-server", "coding"]] = Field(default_factory=set)
    deep_research: bool = False
    research_runs_per_day: int = Field(default=3, ge=1, le=20)
    research_searches: int = Field(default=2, ge=1, le=5)
    research_pages: int = Field(default=5, ge=1, le=12)
    research_seconds: int = Field(default=60, ge=1, le=120)
    research_tokens: int = Field(default=2500, ge=256, le=8192)
    desktop_companion: bool = False
    companion_devices_limit: int = Field(default=5, ge=1, le=20)
    plugin_bundles: bool = False
    plugins_limit: int = Field(default=8, ge=1, le=30)
    skills: bool = False
    skills_limit: int = Field(default=20, ge=1, le=50)
    skill_loads_per_day: int = Field(default=30, ge=1, le=500)
    content_moderation: bool = False
    pwa_install: bool = False
    support_reports: bool = False
    client_api: bool = False
    client_api_daily: int = Field(default=1000, ge=1, le=10000)
    data_retention: bool = False
    localization: bool = False
    prompt_library: bool = False
    saved_prompts_limit: int = Field(default=30, ge=1, le=100)
    answer_style: bool = False
    chat_library: bool = False
    account_security: bool = False
    live_turn_progress: bool = False
    display_models: bool = False
    display_auto_only: bool = False
    brain_knowledge: bool = False
    brain_prompt_tokens: int = Field(default=2048, ge=256, le=8192)
    brain_faq_route: str | None = Field(default=None, max_length=96)
    approved_connectors: bool = False
    connector_calls_per_day: int = Field(default=30, ge=1, le=1000)
    image_generation: bool = False
    generated_images_per_day: int = Field(default=5, ge=1, le=100)
    image_cost_micros: int = Field(default=0, ge=0, le=10000000)
    text_to_speech: bool = False
    spoken_answers_per_day: int = Field(default=20, ge=1, le=1000)
    speech_to_text: bool = False
    transcriptions_per_day: int = Field(default=20, ge=1, le=1000)
    scheduled_tasks: bool = False
    max_schedules: int = Field(default=3, ge=1, le=100)
    live_project_checks: bool = False
    live_project_checks_per_day: int = Field(default=30, ge=1, le=1000)
    chat_sharing: bool = False
    share_links: int = Field(default=5, ge=1, le=100)
    share_views_per_day: int = Field(default=100, ge=1, le=10000)
    data_analysis: bool = False
    analysis_runs_per_day: int = Field(default=5, ge=1, le=100)
    analysis_seconds: int = Field(default=30, ge=1, le=120)
    artifacts: bool = False
    artifact_versions: int = Field(default=30, ge=1, le=1000)
    custom_instructions: bool = False
    chat_memory: bool = False
    memory_per_user: int = Field(default=20, ge=1, le=100)
    memory_per_org: int = Field(default=100, ge=1, le=10000)
    web_tools: bool = False
    web_searches_per_day: int = Field(default=20, ge=0, le=1000)
    web_pages_per_day: int = Field(default=20, ge=0, le=1000)
    max_workspaces: int = Field(default=3, ge=0, le=100)
    workspace_bytes: int = Field(default=2 * 1024 * 1024, ge=1, le=8 * 1024 * 1024)
    workspace_concurrency: int = Field(default=1, ge=1, le=32)
    server_concurrency: int = Field(default=1, ge=1, le=8)
    server_commands_per_hour: int = Field(default=20, ge=1, le=1000)
    server_timeout_seconds: int = Field(default=10, ge=1, le=10)
    server_output_bytes: int = Field(default=65536, ge=1, le=65536)
    workspace_idle_days: int = Field(default=7, ge=1, le=90)


class QuotaExceeded(ValueError):
    pass


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS plans (
        name TEXT PRIMARY KEY, config TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS org_plans (
        org_id INTEGER PRIMARY KEY REFERENCES orgs(id), name TEXT NOT NULL REFERENCES plans(name))""")
    con.execute("""CREATE TABLE IF NOT EXISTS quota_requests (
        org_id INTEGER NOT NULL REFERENCES orgs(id), created REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS quota_request_time ON quota_requests(org_id, created)")


def assigned(con, org_id):
    setup(con)
    row = con.execute("""SELECT config FROM org_plans JOIN plans USING(name)
                         WHERE org_id = ?""", (org_id,)).fetchone()
    return Plan.model_validate_json(row[0]) if row else None


def current(org_id):
    with closing(connect()) as con:
        return assigned(con, org_id)


def check_users(con, org_id):
    plan = assigned(con, org_id)
    if plan and con.execute("SELECT COUNT(*) FROM users WHERE org_id = ?", (org_id,)).fetchone()[0] >= plan.max_users:
        raise QuotaExceeded("Your organization has reached its user limit.")


def month_start(now):
    return datetime.fromtimestamp(now, timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0,
    ).timestamp()


def usage_exists(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_usage'").fetchone()


def check_token_budget(org_id, input_estimate):
    with closing(connect()) as con:
        plan = assigned(con, org_id)
        if plan:
            _check_token_budget(con, org_id, plan, input_estimate, time.time())


def _check_token_budget(con, org_id, plan, input_estimate, now):
    tokens = 0
    if usage_exists(con):
        tokens = con.execute("""
            SELECT COALESCE(SUM(COALESCE(json_extract(value, '$.input_tokens'), json_extract(value, '$.estimated_input_tokens'), 0) +
                                COALESCE(json_extract(value, '$.output_tokens'), json_extract(value, '$.estimated_output_tokens'), 0)), 0)
            FROM ai_usage, json_each(attempts) WHERE org_id = ? AND created >= ?
        """, (org_id, month_start(now))).fetchone()[0]
    if tokens >= plan.monthly_tokens or tokens + input_estimate > plan.monthly_tokens:
        raise QuotaExceeded("Your organization has reached its monthly token budget.")


def admit(con, org_id, sid, profile, text, *, input_estimate=0):
    plan = assigned(con, org_id)
    if not plan:
        return
    if profile not in plan.routes:
        raise QuotaExceeded("This model route is unavailable on your organization's plan.")
    chat_text = con.execute("""
        SELECT json_extract(event, '$.text')
        FROM api_events WHERE org_id = ? AND chat_id = ?
        AND json_extract(event, '$.type') IN ('user', 'done')
    """, (org_id, sid))
    if sum(len(value or "") for value, in chat_text) + len(text) > plan.max_chat_chars:
        raise QuotaExceeded("This chat has reached your plan's length limit. Start a new chat or shorten your message.")
    now = time.time()
    _check_token_budget(con, org_id, plan, input_estimate, now)
    if con.execute("SELECT 1 FROM api_chats WHERE org_id = ? AND busy = 1", (org_id,)).fetchone():
        raise QuotaExceeded("Your organization already has a chat response in progress.")
    con.execute("DELETE FROM quota_requests WHERE org_id = ? AND created <= ?", (org_id, now - 60))
    requests = con.execute("SELECT COUNT(*) FROM quota_requests WHERE org_id = ?", (org_id,)).fetchone()[0]
    if requests >= plan.requests_per_minute:
        raise QuotaExceeded("Your organization has reached its request limit. Try again shortly.")
    con.execute("INSERT INTO quota_requests VALUES (?, ?)", (org_id, now))
