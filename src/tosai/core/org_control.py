"""Organization suspension lookup without tenant content."""
from .tenancy import STAFF_ORG


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS org_suspensions (
        org_id INTEGER PRIMARY KEY REFERENCES orgs(id), suspended INTEGER NOT NULL)""")


def suspended(con, org):
    if org == STAFF_ORG:
        return False
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='org_suspensions'").fetchone():
        return False
    row = con.execute("SELECT suspended FROM org_suspensions WHERE org_id=?", (org,)).fetchone()
    return bool(row and row[0])
