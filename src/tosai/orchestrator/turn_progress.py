"""Persist safe progress summaries for an owner-authorized chat turn."""
from time import monotonic

_NAMES = {
    "web_search": "Searching the web",
    "fetch_page": "Reading a page",
    "read_file": "Reading a file",
    "list_files": "Listing files",
    "search_files": "Searching files",
    "run_command": "Running a check",
    "run_analysis": "Analyzing data",
    "cloud_diagnostic": "Checking a server",
}


class Progress:
    def __init__(self, emit):
        self.emit = emit
        self.started = monotonic()
        self._next = 0
        self.active = {}
        self.begin("thinking", "Thinking")

    def begin(self, key, label):
        if key in self.active:
            return
        self._next += 1
        self.active[key] = (self._next, label, monotonic())
        self.emit({"type": "turn_step", "step": self._next, "label": label,
                   "state": "running", "elapsed_ms": 0})

    def end(self, key, status):
        if active := self.active.pop(key, None):
            step, label, started = active
            self.emit({"type": "turn_step", "step": step, "label": label,
                       "state": status, "elapsed_ms": round((monotonic() - started) * 1000)})

    def observe(self, event):
        kind = event["type"]
        if kind in {"assistant", "assistant_delta"}:
            self.end("thinking", "done")
        elif kind == "tool_call":
            self.end("thinking", "done")
            tool = event.get("tool", "")
            self.begin(tool, _NAMES.get(tool, "Using a tool"))
        elif kind == "tool_result":
            self.end(event.get("tool"), "failed" if event.get("error") else "done")
        elif kind == "project_check_started":
            self.begin("project_check", "Running tests")
        elif kind == "project_check_finished":
            self.end("project_check", "done" if event.get("status") == "completed" else "failed")

    def finish(self, successful):
        for key in tuple(self.active):
            self.end(key, "done" if successful else "failed")


def latency():
    """Summarize recent opted-in turns without returning user or chat data."""
    import json
    import time
    from collections import defaultdict
    from contextlib import closing
    from math import ceil

    from tosai.core.tenancy import connect

    grouped = defaultdict(list)
    with closing(connect()) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='audit_events'").fetchone():
            return []
        rows = con.execute("""
            SELECT entry FROM audit_events WHERE json_extract(entry, '$.event')='chat_latency'
            AND json_extract(entry, '$.ts') >= ? ORDER BY seq DESC LIMIT 5000
        """, (time.time() - 86400,))
        for row, in rows:
            item = json.loads(row)
            grouped[item["profile"]].append(item)

    def percentile(values, fraction):
        ordered = sorted(values)
        return ordered[ceil(len(ordered) * fraction) - 1] if ordered else None

    result = []
    for profile, items in grouped.items():
        row = {"profile": profile, "turns": len(items)}
        for key in ("first_ms", "total_ms"):
            values = [item[key] for item in items if item[key] is not None]
            for name, fraction in (("p50", 0.50), ("p95", 0.95)):
                row[f"{key}_{name}"] = percentile(values, fraction)
        result.append(row)
    return result
