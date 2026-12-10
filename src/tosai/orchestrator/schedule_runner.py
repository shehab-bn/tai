"""Claim recurring tasks at most once per interval and call a model without tools."""
import asyncio
import json
import os
import smtplib
import time
from contextlib import closing
from dataclasses import dataclass
from uuid import uuid4

from tosai.core import audit, org_control, plans
from tosai.core.tenancy import connect

from . import memory, personalization, router, schedules, staff_alerts, state
from .agent import CLOUD_SYSTEM_PROMPT


@dataclass(frozen=True)
class Run:
    schedule: str
    org: int
    user_id: int
    email: str
    role: str
    prompt: str
    profile: str
    notify: bool
    chat: str


SYSTEM = CLOUD_SYSTEM_PROMPT + "\nThis is a scheduled response. Tools are unavailable."


def claim(now):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        schedules.setup(con)
        row = con.execute("""SELECT s.id,s.org_id,s.user_id,u.email,u.role,s.prompt,s.profile,s.email_notice,s.hours
            FROM schedules s JOIN users u ON u.id=s.user_id AND u.org_id=s.org_id AND u.disabled=0
            WHERE s.paused=0 AND s.next_at<=? ORDER BY s.next_at LIMIT 1""", (now,)).fetchone()
        if not row:
            return None
        sid, org, user_id, email, role, prompt, route, notify, hours = row
        chat = uuid4().hex[:12]
        plan = plans.assigned(con, org)
        con.execute("UPDATE schedules SET next_at=? WHERE id=? AND org_id=?", (now + hours * 3600, sid, org))
        try:
            if org_control.suspended(con, org) or not schedules.enabled(plan) or route not in plan.routes:
                raise plans.QuotaExceeded("Scheduled tasks or the selected route are unavailable on this plan.")
            plans.admit(con, org, chat, route, prompt, input_estimate=(len(prompt.encode()) + len(SYSTEM) + 3) // 4)
        except plans.QuotaExceeded as exc:
            con.execute("UPDATE schedules SET outcome=? WHERE id=? AND org_id=?", (str(exc), sid, org))
            audit.record_in(con, "schedule_skipped", email, org_id=org, schedule=sid)
            return None
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
        con.execute("""INSERT INTO api_chats(id,user,role,profile,messages,org_id,title,busy)
            VALUES (?,?,?,?,?,?,?,1)""", (chat, email, role, route, json.dumps(messages), org, "Scheduled task"))
        state._append(con, chat, {"type": "user", "text": prompt}, org)
        con.execute("UPDATE schedules SET outcome='Running', latest_chat=? WHERE id=? AND org_id=?",
                    (chat, sid, org))
        audit.record_in(con, "schedule_started", email, org_id=org, schedule=sid, session=chat)
        return Run(sid, org, user_id, email, role, prompt, route, bool(notify), chat)


def still_allowed(run):
    with closing(connect()) as con:
        row = con.execute("""SELECT 1 FROM schedules s JOIN users u ON u.id=s.user_id AND u.org_id=s.org_id
            WHERE s.id=? AND s.org_id=? AND s.user_id=? AND s.paused=0 AND u.disabled=0""",
                          (run.schedule, run.org, run.user_id)).fetchone()
        plan = plans.assigned(con, run.org)
        return plan if row and not org_control.suspended(con, run.org) and schedules.enabled(plan) and run.profile in plan.routes else None


def finish(run, text, outcome):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        active = con.execute("SELECT 1 FROM api_chats WHERE id=? AND org_id=? AND user=?",
                             (run.chat, run.org, run.email)).fetchone()
        if active:
            if text is not None:
                messages = [
                    {"role": "system", "content": SYSTEM}, {"role": "user", "content": run.prompt},
                    {"role": "assistant", "content": text, personalization.MARKER: True},
                ]
                con.execute("UPDATE api_chats SET messages=? WHERE id=? AND org_id=?",
                            (json.dumps(messages), run.chat, run.org))
                state._append(con, run.chat, {"type": "assistant", "text": text, "model": run.profile}, run.org)
                state._append(con, run.chat, {"type": "done", "text": text}, run.org)
            else:
                state._append(con, run.chat, {"type": "error", "text": outcome}, run.org)
            con.execute("UPDATE api_chats SET busy=0 WHERE id=? AND org_id=?", (run.chat, run.org))
        con.execute("UPDATE schedules SET outcome=? WHERE id=? AND org_id=? AND latest_chat=?",
                    (outcome, run.schedule, run.org, run.chat))
        audit.record_in(con, "schedule_finished", run.email, org_id=run.org, schedule=run.schedule,
                        session=run.chat, result=outcome)


async def invoke(run):
    response = None
    outcome = "Scheduled task was interrupted."
    try:
        plan = still_allowed(run)
        if not plan:
            outcome = "Scheduled task is unavailable."
            return
        context = memory.prompt(run.org, run.email, plan)
        messages = [{"role": "system", "content": SYSTEM + ("\n" + context if context else "")},
                    {"role": "user", "content": run.prompt}]
        plans.check_token_budget(run.org, router.request_tokens(messages, []))
        async with asyncio.timeout(90):
            reply, _ = await router.complete(messages, [], run.profile, identity=(run.org, run.email))
        text = (reply.content or "").encode()[:65536].decode(errors="ignore")
        if getattr(reply, "tool_calls", None) or not text:
            outcome = "Scheduled tasks cannot call tools. No response was saved."
        elif still_allowed(run):
            response = text
            outcome = "Completed"
        else:
            outcome = "Scheduled task was paused or access changed."
    except plans.QuotaExceeded as exc:
        outcome = str(exc)
    except Exception:
        outcome = "Scheduled task failed."
    finally:
        finish(run, response, outcome)
    if run.notify and os.getenv("TOSAI_SCHEDULE_EMAIL") == "1" and still_allowed(run):
        try:
            await asyncio.to_thread(staff_alerts._send, run.email, "A scheduled task ran. Open TosAI for its status.",
                                    subject="TosAI scheduled task")
        except (OSError, ValueError, smtplib.SMTPException):
            audit.record("schedule_email_failed", run.email, org_id=run.org, schedule=run.schedule)


async def loop():
    with closing(connect()) as con, con:
        schedules.setup(con)
        con.execute("UPDATE schedules SET outcome='Interrupted by restart' WHERE outcome='Running'")
    while True:
        if (run := claim(time.time())) is not None:
            await invoke(run)
        await asyncio.sleep(15)
