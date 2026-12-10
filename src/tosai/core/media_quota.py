"""Daily plan admission for official media-provider requests."""
from contextlib import closing
from datetime import UTC, datetime

from . import plans
from .tenancy import connect

OPERATIONS = {
    "transcribe": ("speech_to_text", "transcriptions_per_day"),
    "image": ("image_generation", "generated_images_per_day"),
    "speak": ("text_to_speech", "spoken_answers_per_day"),
}


def day():
    return datetime.now(UTC).date().isoformat()


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS paid_media_usage (
        org_id INTEGER NOT NULL, day TEXT NOT NULL, operation TEXT NOT NULL, count INTEGER NOT NULL,
        PRIMARY KEY(org_id,day,operation)
    )""")


def setup_costs(con):
    con.execute("""CREATE TABLE IF NOT EXISTS image_cost_estimates (
        org_id INTEGER NOT NULL, day TEXT NOT NULL, micros INTEGER NOT NULL, images INTEGER NOT NULL,
        PRIMARY KEY(org_id,day)
    )""")


def record_image_cost(org_id, micros):
    with closing(connect()) as con, con:
        setup_costs(con)
        con.execute("""INSERT INTO image_cost_estimates VALUES (?,?,?,1)
            ON CONFLICT(org_id,day) DO UPDATE SET micros=micros+excluded.micros, images=images+1
            """, (org_id, day(), micros))


def enabled(plan, operation):
    return bool(plan and getattr(plan, OPERATIONS[operation][0]))


def admit(org, operation):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plan = plans.assigned(con, org)
        if not enabled(plan, operation):
            raise PermissionError("This feature is unavailable on your plan.")
        setup(con)
        limit = getattr(plan, OPERATIONS[operation][1])
        if not con.execute("""INSERT INTO paid_media_usage VALUES (?,?,?,1)
            ON CONFLICT(org_id,day,operation) DO UPDATE SET count=count+1 WHERE count<?
            """, (org, day(), operation, limit)).rowcount:
            raise plans.QuotaExceeded("Daily media request limit reached.")
