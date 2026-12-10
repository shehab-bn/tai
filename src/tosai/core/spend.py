"""Durable admission for priced model calls."""
from contextlib import closing
from decimal import Decimal, ROUND_CEILING
import time

from . import plans
from .tenancy import connect


class SpendDenied(plans.QuotaExceeded):
    pass


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS paid_switch (
        id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS spend_caps (
        org_id INTEGER PRIMARY KEY REFERENCES orgs(id), monthly INTEGER, daily INTEGER)""")
    con.execute("""CREATE TABLE IF NOT EXISTS spend_ledger (
        id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
        user TEXT NOT NULL, created REAL NOT NULL, charge INTEGER NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS spend_org_at ON spend_ledger(org_id, created)")


def paused(con):
    row = con.execute("SELECT paused FROM paid_switch WHERE id=1").fetchone()
    return bool(row and row[0])


def caps(con, org_id):
    return con.execute("SELECT monthly, daily FROM spend_caps WHERE org_id=?", (org_id,)).fetchone() or (None, None)


def require_paid(identity=None, *, priced=False):
    with closing(connect()) as con:
        setup(con)
        if paused(con):
            raise SpendDenied("Paid providers are temporarily paused.")
        if identity and not priced and any(cap is not None for cap in caps(con, identity[0])):
            raise SpendDenied("This paid operation has no price configured for your spending limits.")


def totals(con, org_id, now, user=None):
    return con.execute("""
        SELECT COALESCE(SUM(charge), 0) FROM spend_ledger
        WHERE org_id=? AND created>=? AND (? IS NULL OR user=?)
    """, (org_id, plans.month_start(now) if user is None else now - now % 86400, user, user)).fetchone()[0]


def quote(input_tokens, output_tokens, entry):
    # Prices are in USD per million tokens. The resulting charge is in microdollars.
    value = (Decimal(str(entry["input_cost"])) * input_tokens
             + Decimal(str(entry["output_cost"])) * output_tokens)
    return min(10**15, int(value.to_integral_value(rounding=ROUND_CEILING)))


def reserve(identity, input_tokens, output_tokens, entry, *, now=None, require_caps=False):
    if identity is None:
        if require_caps:
            raise SpendDenied("Client spending limits are unavailable.")
        require_paid()
        return None
    org_id, user = identity
    timestamp = time.time() if now is None else now
    priced = bool(entry["input_cost"] and entry["output_cost"])
    charge = quote(input_tokens, output_tokens, entry)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if paused(con):
            raise SpendDenied("Paid providers are temporarily paused.")
        monthly, daily = caps(con, org_id)
        if require_caps and (monthly is None or daily is None):
            raise SpendDenied("Client spending limits are unavailable.")
        if not priced and (monthly is not None or daily is not None):
            raise SpendDenied("This model has no price configured for your spending limits.")
        for cap, scoped_user, label in ((monthly, None, "monthly organization"), (daily, user, "daily account")):
            if cap is not None:
                used = totals(con, org_id, timestamp, scoped_user)
                if used >= cap or used + charge > cap:
                    raise SpendDenied(f"Your {label} spending limit has been reached.")
        if charge:
            return con.execute("INSERT INTO spend_ledger(org_id, user, created, charge) VALUES (?, ?, ?, ?)",
                               (org_id, user, timestamp, charge)).lastrowid
    return None


def settle(reservation, usage, entry):
    if reservation is None:
        return
    inputs, outputs = getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None)
    if type(inputs) is int and type(outputs) is int and inputs >= 0 and outputs >= 0:
        with closing(connect()) as con, con:
            con.execute("UPDATE spend_ledger SET charge=? WHERE id=?", (quote(inputs, outputs, entry), reservation))
