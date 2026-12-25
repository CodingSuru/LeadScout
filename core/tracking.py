# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Where each lead stands: status, notes and follow-up date. Kept per project and matched by company + name,
so it survives new search runs."""
import datetime

from . import db

STATUSES = ["new", "contacted", "replied", "won", "lost"]


def init():
    with db._lock, db._conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS lead_status(project_id INTEGER, key TEXT, status TEXT DEFAULT 'new',
            note TEXT DEFAULT '', follow_up TEXT DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(project_id, key))""")


def key_of(row):
    who = (row.get("name") or row.get("email") or "").strip().lower()
    return f"{(row.get('domain') or '').lower()}|{who}"


def get(project_id):
    init()
    with db._lock, db._conn() as c:
        return {r["key"]: dict(r) for r in c.execute("SELECT * FROM lead_status WHERE project_id=?", (project_id,))}


def save(project_id, key, **changes):
    """Change only what is given. Raises ValueError for a bad status or date."""
    init()
    old = get(project_id).get(key) or {"status": "new", "note": "", "follow_up": ""}
    new = {k: old[k] for k in ("status", "note", "follow_up")}
    for k in new:
        if changes.get(k) is not None:
            new[k] = str(changes[k]).strip()[:2000]
    if new["status"] not in STATUSES:
        raise ValueError("Unknown status.")
    if new["follow_up"]:
        datetime.date.fromisoformat(new["follow_up"])
    with db._lock, db._conn() as c:
        c.execute("""INSERT OR REPLACE INTO lead_status(project_id,key,status,note,follow_up) VALUES(?,?,?,?,?)""",
                  (project_id, key, new["status"], new["note"], new["follow_up"]))
    return new


def annotate(rows, project_id):
    saved, today = get(project_id), datetime.date.today().isoformat()
    for r in rows:
        r["lead_key"] = key_of(r)
        t = saved.get(r["lead_key"]) or {}
        r["lead_status"] = t.get("status") or "new"
        r["note"], r["follow_up"] = t.get("note", ""), t.get("follow_up", "")
        r["due"] = bool(r["follow_up"] and r["follow_up"] <= today and r["lead_status"] not in ("won", "lost"))
    return rows


def delete_project(project_id):
    init()
    with db._lock, db._conn() as c:
        c.execute("DELETE FROM lead_status WHERE project_id=?", (project_id,))
