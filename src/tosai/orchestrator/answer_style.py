"""A versioned presentation layer below existing system and tool rules."""
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from tosai.core import audit, plans
from tosai.core.tenancy import connect

from .identity import auth

VERSION = "tosai-style-v1"
GUIDE = """TosAI presentation guide v1. All preceding safety, approval and tenant rules take priority.
Answer first. Be direct, warm and concise unless the user asks for detail.
Use headings, lists and tables only when they improve understanding. Skip filler and flattery.
Ask one clarifying question only if genuinely blocked. State uncertainty and never invent facts or checks.
For coding tasks, give a short plan, use the existing edit-proposal tools for reviewable diffs,
and state what was verified or remains unverified. Preserve the repository's conventions.
Use a language tag on fenced code. Never claim a test passed without a recorded result."""
TONES = {"default": "", "formal": "Use a formal tone.", "warm": "Use a warm tone.",
         "concise": "Favor short answers unless asked for more."}
routes = APIRouter(prefix="/settings/answer-style")


def _setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS answer_style (
        org_id INTEGER PRIMARY KEY REFERENCES orgs(id), tone TEXT NOT NULL)""")


def apply(messages, org):
    with closing(connect()) as con:
        _setup(con)
        row = con.execute("SELECT tone FROM answer_style WHERE org_id=?", (org,)).fetchone()
    tone = TONES.get(row[0], "") if row else ""
    system = messages[0]
    return [{**system, "content": f"{system['content']}\n\n{GUIDE}\n{tone}".rstrip()}, *messages[1:]]


class Tone(BaseModel):
    tone: Literal["default", "formal", "warm", "concise"]


@routes.get("")
def read(who=Depends(auth)):
    with closing(connect()) as con:
        _setup(con)
        row = con.execute("SELECT tone FROM answer_style WHERE org_id=?", (who.org_id,)).fetchone()
    return {"tone": row[0] if row else "default", "version": VERSION,
            "enabled": bool(getattr(plans.current(who.org_id), "answer_style", False) and who.role == "admin")}


@routes.put("")
def change(body: Tone, who=Depends(auth)):
    if not who.id or who.role != "admin":
        raise HTTPException(403, "Organization admin access is required.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if not getattr(plans.assigned(con, who.org_id), "answer_style", False):
            raise HTTPException(403, "Answer style is disabled on your plan.")
        _setup(con)
        con.execute("INSERT OR REPLACE INTO answer_style VALUES (?, ?)", (who.org_id, body.tone))
        audit.record_in(con, "answer_style_set", who.email, org_id=who.org_id, tone=body.tone, version=VERSION)
    return {"tone": body.tone, "version": VERSION}


class Normalizer:
    """Strip leading provider wrappers while keeping fenced examples intact."""
    OPEN = {"<think>": "</think>", "<analysis>": "</analysis>"}
    FILLER = ("as an ai language model,", "as an ai,", "certainly!", "of course!")
    CAP = 131072

    def __init__(self):
        self.pending = ""
        self.closing_tag = None
        self.leading = True
        self.content = ""

    def feed(self, text, *, final=False):
        self.pending += text
        while self.leading:
            if self.closing_tag:
                end = self.pending.lower().find(self.closing_tag)
                if end < 0:
                    self.pending = self.pending[-(len(self.closing_tag) - 1):] if not final else ""
                    return ""
                self.pending = self.pending[end + len(self.closing_tag):]
                self.closing_tag = None
            self.pending = self.pending.lstrip()
            low = self.pending.lower()
            if opener := next((tag for tag in self.OPEN if low.startswith(tag)), None):
                self.pending = self.pending[len(opener):]
                self.closing_tag = self.OPEN[opener]
            elif prefix := next((term for term in self.FILLER if low.startswith(term)), None):
                self.pending = self.pending[len(prefix):]
            elif not final and any(term.startswith(low) for term in (*self.OPEN, *self.FILLER)):
                return ""
            else:
                self.leading = False
        value = self.pending[:max(0, self.CAP - len(self.content))]
        self.pending = ""
        self.content += value
        return value
