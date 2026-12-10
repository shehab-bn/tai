"""Staff-only, human-approved data analysis and scoped attachment delivery."""
import base64
import csv
from contextlib import closing
import hashlib
import io
import json
import os
import re
from importlib.resources import files
from types import SimpleNamespace
from unicodedata import normalize
from uuid import uuid4

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from tosai.core import audit, media_quota, plans
from tosai.core.policy import Risk, role_max_risk
from tosai.core.settings import cloud_mode
from tosai.core.tenancy import STAFF_ORG, connect

from . import analysis_inputs, attachment_content, attachment_store, workspace_runner
from .analysis_worker import NAMES, OUTPUT_BYTES
from .workspace_process import Limits

TOOL = "run_analysis"
DEFINITION = {"type": "function", "function": {
    "name": TOOL,
    "description": (
        "Request human approval to run Python on attached CSV/XLSX datasets. "
        "In the supplied ID order, read /inputs/1.csv or /inputs/1.xlsx, /inputs/2.csv or "
        "/inputs/2.xlsx, etc. Write results to /work/output/result.txt, /work/output/result.csv "
        "or /work/output/chart.png. Pandas, NumPy, openpyxl and Matplotlib are available. "
        "Set MPLCONFIGDIR=/work and use a noninteractive backend. No network."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "attachment_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 5},
            "code": {"type": "string", "maxLength": 16000},
        },
        "required": ["attachment_ids", "code"],
        "additionalProperties": False,
    },
}}


def _plan_name(org):
    if org == STAFF_ORG and not cloud_mode():
        return os.getenv("TOSAI_STAFF_ANALYSIS_PLAN")
    return None


def _plan(con, org):
    name = _plan_name(org)
    if name:
        plans.setup(con)
        row = con.execute("SELECT config FROM plans WHERE name=?", (name,)).fetchone()
        if row:
            plan = plans.Plan.model_validate_json(row[0])
            if plan.data_analysis:
                return plan
    return None


def available(org):
    if not _plan_name(org):
        return False
    with closing(connect()) as con, con:
        return _plan(con, org) is not None


def _current(con, scope, approver):
    org, _, email = scope
    plan = _plan(con, org)
    if plan is None:
        raise PermissionError("Data analysis is unavailable on your plan.")
    for address in {email, approver}:
        row = con.execute("SELECT role FROM users WHERE org_id=? AND email=? AND disabled=0",
                          (org, address)).fetchone()
        if row is None or role_max_risk(row[0]) < Risk.CHANGE:
            raise PermissionError("Your role cannot run data analysis.")
    return plan


def _profiles(plan):
    values = []
    for name, default, hard in (
        ("MEMORY_MIB", 512, 2048), ("CPUS", 1, 4), ("PIDS", 64, 256), ("SECONDS", 30, 120),
    ):
        value = int(os.getenv("TOSAI_ANALYSIS_" + name, str(default)))
        if not 1 <= value <= hard:
            raise ValueError("Invalid analysis sandbox limits.")
        values.append(value)
    memory, cpus, pids, seconds = values
    return Limits(memory, str(cpus), pids, min(seconds, plan.analysis_seconds))


def _datasets(con, scope, ids):
    datasets = {}
    total = 0
    for index, aid in enumerate(ids, 1):
        _, size = attachment_store.get(con, scope, aid)
        total += size
        if size > analysis_inputs.MAX_BYTES or total > 16 * 1024 * 1024:
            raise ValueError("Analysis input exceeds the dataset size limit.")
        name, _, raw = attachment_store.get(con, scope, aid, download=True)
        suffix = analysis_inputs.validate_dataset(name, raw)
        datasets[f"{index}{suffix}"] = raw
    return datasets


def _prepare_outputs(output, plan, org, profile):
    result = json.loads(output)
    if not isinstance(result, dict) or not result or set(result) - set(NAMES):
        raise ValueError("No supported output files or invalid analysis output.")
    attachments = []
    total = 0
    for name, encoded in result.items():
        if not isinstance(encoded, str):
            raise ValueError("Invalid analysis output.")
        raw = base64.b64decode(encoded, validate=True)
        total += len(raw)
        if total > OUTPUT_BYTES:
            raise ValueError("Analysis output exceeds the size limit.")
        if name == "chart.png":
            if attachment_content.sniff(raw) != "PNG":
                raise ValueError("Invalid analysis chart.")
            clean, _, mime = attachment_content.prepare(raw, "PNG", plan.attachment_file_bytes, org,
                                                        analysis_limits=profile)
            attachments.append((name, mime, "image", clean, ""))
        else:
            clean, _, mime = attachment_content.prepare(raw, "TEXT", plan.attachment_text_bytes, org)
            if name == "result.csv":
                analysis_inputs.validate_dataset(name, clean)
                rows = csv.reader(io.StringIO(clean.decode("utf-8-sig")), strict=True)
                # CSV downloads can be opened by spreadsheet apps that execute formulas.
                for row in rows:
                    if any(normalize("NFKC", cell).lstrip().startswith(("=", "+", "-", "@"))
                           and not re.fullmatch(r"[+-][0-9]+(?:\.[0-9]+)?", cell.strip()) for cell in row):
                        raise ValueError("Formula-like cells are refused in CSV output.")
                mime = "text/csv"
            attachments.append((name, mime, "text", clean, ""))
    return attachments


def _reserve(owner, sid, ids, approver, run_id, code):
    with attachment_store.owned(owner, sid, write=True) as (con, scope):
        plan = _current(con, scope, approver)
        profile = _profiles(plan)
        datasets = _datasets(con, scope, ids)
        con.execute("""CREATE TABLE IF NOT EXISTS analysis_daily (
            org_id INTEGER NOT NULL REFERENCES orgs(id), day TEXT NOT NULL,
            count INTEGER NOT NULL, PRIMARY KEY(org_id, day))""")
        if not con.execute("""INSERT INTO analysis_daily VALUES (?, ?, 1)
            ON CONFLICT(org_id,day) DO UPDATE SET count=count+1 WHERE count<?
            """, (owner.org_id, media_quota.day(), plan.analysis_runs_per_day)).rowcount:
            raise plans.QuotaExceeded("Daily analysis run limit reached.")
        audit.record_in(con, TOOL, owner.email, org_id=owner.org_id, chat=sid, run=run_id,
                        approver=approver, inputs=len(ids), seconds=profile.seconds,
                        code_hash=hashlib.sha256(code.encode()).hexdigest(), result="started")
    return plan, profile, datasets


def _run(owner, sid, ids, code, approver, run_id):
    plan, profile, datasets = _reserve(owner, sid, ids, approver, run_id, code)
    worker = files(__package__).joinpath("analysis_worker.py").read_bytes()
    result = workspace_runner.execute(
        {"analysis.py": code.encode(), "analysis_worker.py": worker},
        16 * 1024 * 1024, ("python", "-I", "analysis_worker.py"),
        org_id=owner.org_id, org_limit=1, analysis_limits=profile, analysis_inputs=datasets,
        output_limit=OUTPUT_BYTES * 4 // 3 + 512,
    )
    if "error" in result or result.get("exit_code") != 0:
        return False
    attachments = _prepare_outputs(result["output"], plan, owner.org_id, profile)

    def authorize(con):
        _current(con, (owner.org_id, sid, owner.email), approver)

    def record(con, items):
        from . import state

        state._append(con, sid, {"type": "analysis_completed",
                               "attachment_ids": [item["id"] for item in items]}, owner.org_id)
        audit.record_in(con, TOOL, owner.email, org_id=owner.org_id, chat=sid, run=run_id,
                        result="completed", outputs=len(items), size=sum(item["size"] for item in items))

    attachment_store.save(owner, sid, attachments, authorize=authorize, on_save=record)
    return True


async def dispatch(session, args, approve, emit, allowed):
    from .agent import ApprovalRequest

    run_id = uuid4().hex
    outcome = "refused"
    owner = SimpleNamespace(org_id=session.org_id, email=session.user)
    try:
        if not allowed or not available(session.org_id):
            return "Data analysis is unavailable in this chat."
        if not isinstance(args, dict) or set(args) != {"attachment_ids", "code"}:
            raise ValueError
        ids, code = args["attachment_ids"], args["code"]
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 5
                or any(not isinstance(aid, str) or not re.fullmatch(r"[a-f0-9]{32}", aid) for aid in ids)
                or len(set(ids)) != len(ids) or not isinstance(code, str)
                or not 1 <= len(code.encode()) <= 16000 or "\x00" in code):
            raise ValueError
        attachment_content._reject_secret(code)
        if workspace_runner.configuration(analysis=True) is None:
            return "Data analysis sandbox is not set up."
        with attachment_store.owned(owner, session.id) as (con, scope):
            _current(con, scope, session.user)
            for aid in ids:
                attachment_store.get(con, scope, aid)
        request = ApprovalRequest(run_id, session.id, TOOL, {"attachment_ids": ids, "code": code}, "change",
                                  "Run this exact Python code on these datasets in the offline sandbox.")
        await emit({"type": "approval_needed", **request.__dict__})
        accepted, approver = await approve(request)
        if not accepted or approver != session.user:
            outcome = "declined"
            return "Analysis was not approved. Do not retry it on this turn."
        if not await run_in_threadpool(_run, owner, session.id, ids, code, approver, run_id):
            outcome = "failed"
            return "Analysis failed or exceeded a sandbox limit. No results were saved."
        outcome = "completed"
        await emit({"type": "tool_result", "tool": TOOL, "error": False, "preview": "Analysis results saved."})
        return "Analysis results are attached to the chat."
    except plans.QuotaExceeded as exc:
        outcome = "quota"
        return str(exc)
    except (ValueError, PermissionError, HTTPException):
        return "Analysis refused. Check your plan, access, datasets and output limits."
    finally:
        if outcome != "completed":
            audit.record(TOOL, session.user, org_id=session.org_id, chat=session.id, run=run_id, result=outcome)
