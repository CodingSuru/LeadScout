# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import contextlib, contextvars, json, os, sqlite3, threading

from . import errors, profile as _profile

DB_PATH = os.environ.get("LEADSCOUT_DB", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "leads.db"))
_lock = threading.RLock()
_path = contextvars.ContextVar("leadscout_db", default=None)  # online mode: each signed-in user has their own file


def path():
    return _path.get() or DB_PATH


def use(p):
    return _path.set(p)


def release(token):
    _path.reset(token)


def bind(fn):
    """A new thread does not inherit the current user's database: carry it over."""
    mine = _path.get()

    def run(*args, **kwargs):
        token = _path.set(mine)
        try:
            return fn(*args, **kwargs)
        finally:
            _path.reset(token)
    return run


@contextlib.contextmanager
def _conn():
    """One transaction on its own connection, always closed afterwards (sqlite3's own 'with' does not close)."""
    c = sqlite3.connect(path(), check_same_thread=False, timeout=30)  # wait up to 30 s if another thread/program holds the file
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def _q(n):
    return ",".join("?" * n)


def check():
    """(ok, message) for the Setup panel."""
    try:
        with _lock, _conn() as c:
            c.execute("SELECT 1 FROM projects LIMIT 1")
        return True, path()
    except Exception as e:
        errors.record("database check", e)
        return False, f"{type(e).__name__}: {e}"


def init():
    with _lock, _conn() as c:
        try:
            c.execute("PRAGMA journal_mode=WAL")  # readers no longer block the writer (fewer 'database is locked')
        except Exception:
            pass
        c.execute("""CREATE TABLE IF NOT EXISTS projects(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE COLLATE NOCASE,
            created TEXT DEFAULT CURRENT_TIMESTAMP)""")
        c.execute("""CREATE TABLE IF NOT EXISTS versions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, number INTEGER, profile TEXT,
            created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(project_id, number))""")

        def cols(t):
            return [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
        legacy = bool(cols("companies")) and "version_id" not in cols("companies")
        if legacy:
            c.execute("ALTER TABLE companies RENAME TO companies_old")
            c.execute("ALTER TABLE people RENAME TO people_old")
        c.execute("""CREATE TABLE IF NOT EXISTS companies(
            version_id INTEGER, domain TEXT, name TEXT, fit INTEGER, reasons TEXT, size_hint TEXT, geo TEXT,
            phone TEXT, inboxes TEXT, status TEXT, source_url TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(version_id, domain))""")
        c.execute("""CREATE TABLE IF NOT EXISTS people(
            id INTEGER PRIMARY KEY AUTOINCREMENT, version_id INTEGER, domain TEXT, name TEXT, role TEXT,
            email TEXT, basis TEXT, smtp TEXT, tier TEXT, name_conf INTEGER, source_url TEXT,
            created TEXT DEFAULT CURRENT_TIMESTAMP, route TEXT DEFAULT '', flags TEXT DEFAULT '',
            direct_phone TEXT DEFAULT '', verify TEXT DEFAULT '', verify_detail TEXT DEFAULT '',
            verified_at TEXT DEFAULT '', UNIQUE(version_id, domain, name))""")
        for col in ("direct_phone", "verify", "verify_detail", "verified_at"):
            try:
                c.execute(f"ALTER TABLE people ADD COLUMN {col} TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
        for table, col, kind in (("companies", "details", "TEXT DEFAULT ''"), ("people", "linkedin", "TEXT DEFAULT ''"),
                                 ("people", "seniority", "TEXT DEFAULT ''"), ("people", "department", "TEXT DEFAULT ''"),
                                 ("people", "provider", "TEXT DEFAULT ''"), ("people", "confidence", "INTEGER DEFAULT 0"),
                                 ("companies", "source", "TEXT DEFAULT 'auto'")):
            if col not in cols(table):
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
        c.execute("CREATE TABLE IF NOT EXISTS suppression(value TEXT PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP)")
        if legacy:  # keep everything you collected before projects existed
            pid = c.execute("INSERT INTO projects(name) VALUES('Imported (earlier searches)')").lastrowid
            vid = c.execute("INSERT INTO versions(project_id,number,profile) VALUES(?,1,'{}')", (pid,)).lastrowid
            pc = cols("people_old")
            sel = lambda col: col if col in pc else "''"
            c.execute("""INSERT INTO companies(version_id,domain,name,fit,reasons,size_hint,geo,phone,inboxes,status,source_url,created)
                         SELECT ?,domain,name,fit,reasons,size_hint,geo,phone,inboxes,status,source_url,created FROM companies_old""", (vid,))
            c.execute(f"""INSERT INTO people(version_id,domain,name,role,email,basis,smtp,tier,name_conf,source_url,created,route,flags)
                          SELECT ?,domain,name,role,email,basis,smtp,tier,name_conf,source_url,created,{sel('route')},{sel('flags')}
                          FROM people_old""", (vid,))
            c.execute("DROP TABLE companies_old")
            c.execute("DROP TABLE people_old")


# ---------------- projects & versions ----------------
def create_project(name):
    name = (name or "").strip()
    if not name:
        raise ValueError("A name for the lead list is required.")
    with _lock, _conn() as c:
        try:
            return c.execute("INSERT INTO projects(name) VALUES(?)", (name,)).lastrowid
        except sqlite3.IntegrityError:
            raise ValueError(f'A lead list named "{name}" already exists.')


def project_exists(pid):
    with _lock, _conn() as c:
        return c.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone() is not None


def create_version(project_id, profile):
    with _lock, _conn() as c:
        n = (c.execute("SELECT MAX(number) m FROM versions WHERE project_id=?", (project_id,)).fetchone()["m"] or 0) + 1
        return c.execute("INSERT INTO versions(project_id,number,profile) VALUES(?,?,?)",
                         (project_id, n, json.dumps(profile))).lastrowid


def get_version(vid):
    with _lock, _conn() as c:
        r = c.execute("""SELECT v.id, v.project_id, v.number, v.profile, v.created, p.name AS project,
                         (SELECT MAX(number) FROM versions WHERE project_id=v.project_id) AS latest
                         FROM versions v JOIN projects p ON p.id=v.project_id WHERE v.id=?""", (vid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        try:
            d["profile"] = _profile.normalize(json.loads(d["profile"] or "{}"))
        except Exception as e:  # damaged JSON: the version still opens, just without its saved profile
            errors.record(f"saved profile of version {vid}", e)
            d["profile"] = _profile.normalize({})
        return d


def visible(vid, only=False):
    """Version ids whose data this version may see: itself and every OLDER version of the same project."""
    if only:
        return [vid]
    with _lock, _conn() as c:
        rows = c.execute("""SELECT id FROM versions WHERE project_id=(SELECT project_id FROM versions WHERE id=?)
                            AND number<=(SELECT number FROM versions WHERE id=?) ORDER BY number""", (vid, vid)).fetchall()
        return [r["id"] for r in rows] or [vid]


def projects():
    with _lock, _conn() as c:
        out = []
        for p in c.execute("SELECT * FROM projects ORDER BY id DESC").fetchall():
            vs = []
            for v in c.execute("SELECT * FROM versions WHERE project_id=? ORDER BY number DESC", (p["id"],)).fetchall():
                ppl = c.execute("SELECT COUNT(*) n FROM people WHERE version_id=?", (v["id"],)).fetchone()["n"]
                cos = c.execute("SELECT COUNT(*) n FROM companies WHERE version_id=? AND status='qualified'", (v["id"],)).fetchone()["n"]
                vs.append(dict(id=v["id"], number=v["number"], created=v["created"], people=ppl, companies=cos))
            out.append(dict(id=p["id"], name=p["name"], created=p["created"], versions=vs))
        return out


def delete_project(pid):
    with _lock, _conn() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM versions WHERE project_id=?", (pid,))]
        for t in ("people", "companies"):
            c.execute(f"DELETE FROM {t} WHERE version_id IN ({_q(len(ids))})", ids)
        c.execute("DELETE FROM versions WHERE project_id=?", (pid,))
        c.execute("DELETE FROM projects WHERE id=?", (pid,))


def project_of_version(vid):
    v = get_version(vid)
    return v["project_id"] if v else None


# ---------------- leads ----------------
def has_company(domain, vids):
    with _lock, _conn() as c:
        return c.execute(f"SELECT 1 FROM companies WHERE domain=? AND version_id IN ({_q(len(vids))})",
                         [domain] + list(vids)).fetchone() is not None


def save_company(d):
    d = dict({"details": "", "source": "auto"}, **d)
    with _lock, _conn() as c:
        c.execute("""INSERT OR REPLACE INTO companies(version_id,domain,name,fit,reasons,size_hint,geo,phone,inboxes,status,source_url,details,source)
                     VALUES(:version_id,:domain,:name,:fit,:reasons,:size_hint,:geo,:phone,:inboxes,:status,:source_url,:details,:source)""", d)


def add_person(d):
    d = dict({"linkedin": "", "seniority": "", "department": "", "provider": "", "confidence": 0}, **d)
    with _lock, _conn() as c:
        try:
            c.execute("""INSERT INTO people(version_id,domain,name,role,email,basis,smtp,tier,name_conf,source_url,route,flags,direct_phone,verify,verify_detail,linkedin,seniority,department,provider,confidence)
                         VALUES(:version_id,:domain,:name,:role,:email,:basis,:smtp,:tier,:name_conf,:source_url,:route,:flags,:direct_phone,:verify,:verify_detail,:linkedin,:seniority,:department,:provider,:confidence)""", d)
            return True
        except sqlite3.IntegrityError:
            return False


def people(vids, tiers="AB"):
    q = (f"""SELECT p.*, c.name AS company, c.fit AS fit, c.phone AS phone, c.inboxes AS inboxes, c.details AS details, 'v'||v.number AS version,
             c.source AS source, datetime(p.created,'localtime') AS found_at
             FROM people p JOIN companies c ON c.domain=p.domain AND c.version_id=p.version_id
             JOIN versions v ON v.id=p.version_id
             WHERE p.version_id IN ({_q(len(vids))}) AND p.tier IN ({_q(len(tiers))})
             ORDER BY p.tier ASC, c.fit DESC, p.id DESC""")
    with _lock, _conn() as c:
        rows = [dict(r) for r in c.execute(q, list(vids) + list(tiers))]
    stop = suppressed()
    return [r for r in rows if r["domain"] not in stop and r["email"].lower() not in stop]


def companies(vids, status):
    q = (f"""SELECT c.*, 'v'||v.number AS version, datetime(c.created,'localtime') AS found_at FROM companies c JOIN versions v ON v.id=c.version_id
             WHERE c.version_id IN ({_q(len(vids))}) AND c.status=? ORDER BY c.fit DESC""")
    with _lock, _conn() as c:
        rows = [dict(r) for r in c.execute(q, list(vids) + [status])]
    stop = suppressed()
    out = []
    for r in rows:
        if r["domain"] in stop:
            continue
        r["inboxes"] = ", ".join(e for e in (r["inboxes"] or "").split(", ") if e not in stop)
        out.append(r)
    return out


def clear_version(vid):
    """Removes only this version's own rows. Older versions are untouched."""
    with _lock, _conn() as c:
        c.execute("DELETE FROM people WHERE version_id=?", (vid,))
        c.execute("DELETE FROM companies WHERE version_id=?", (vid,))


def delete_person(pid):
    with _lock, _conn() as c:
        c.execute("DELETE FROM people WHERE id=?", (pid,))


def flag_duplicate_names(vid, vids):
    """Same name at 2+ companies (within the data this version can see) = placeholder/testimonial.
    Only this version's rows are changed; older versions are never modified."""
    with _lock, _conn() as c:
        rows = c.execute(f"""SELECT lower(name) n FROM people WHERE version_id IN ({_q(len(vids))})
                             GROUP BY lower(name) HAVING COUNT(DISTINCT domain)>1""", list(vids)).fetchall()
        for r in rows:
            c.execute("""UPDATE people SET tier='C', flags=flags || 'same name on several companies (likely placeholder); '
                         WHERE version_id=? AND lower(name)=? AND basis NOT IN ('found','role inbox') AND tier!='C'""",
                      (vid, r["n"]))


def pending_verify(vids):
    """Emails that still need (or deserve a retry of) verification: guesses and published ones alike."""
    q = (f"""SELECT id, email, name, domain FROM people WHERE version_id IN ({_q(len(vids))})
             AND email!='' AND verify IN ('pending','unknown','unchecked','')
             ORDER BY CASE tier WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END, name_conf DESC, id""")
    with _lock, _conn() as c:
        return [dict(r) for r in c.execute(q, list(vids))]


def set_verify(pid, status, detail):
    """Store a verification result. A mailbox the server accepted also proves the person belongs to that company."""
    with _lock, _conn() as c:
        c.execute("UPDATE people SET verify=?, verify_detail=?, verified_at=datetime('now') WHERE id=?", (status, detail, pid))
        if status == "valid":
            c.execute("""UPDATE people SET confidence=MIN(100,confidence+20), flags=replace(flags,'email is a guess; ','')
                         WHERE id=?""", (pid,))
            # a working mailbox does not repair a weak identity, so those rows keep their tier
            c.execute("""UPDATE people SET tier='A' WHERE id=? AND flags NOT LIKE '%not on a team page%'
                         AND flags NOT LIKE '%many founders%' AND flags NOT LIKE '%same name%'""", (pid,))
        elif status == "invalid":
            c.execute("""UPDATE people SET tier='C', confidence=MAX(0,confidence-40), flags=flags || 'email bounced in verification; '
                         WHERE id=? AND flags NOT LIKE '%email bounced%'""", (pid,))


def update_version_profile(vid, profile):
    with _lock, _conn() as c:
        c.execute("UPDATE versions SET profile=? WHERE id=?", (json.dumps(profile), vid))


def project_version_ids(vid):
    """Every version of the project this version belongs to (used so no company is collected twice)."""
    with _lock, _conn() as c:
        rows = c.execute("SELECT id FROM versions WHERE project_id=(SELECT project_id FROM versions WHERE id=?)", (vid,)).fetchall()
        return [r["id"] for r in rows] or [vid]


# ---------------- do-not-contact list (kept across all projects) ----------------
def suppressed():
    with _lock, _conn() as c:
        return {r["value"] for r in c.execute("SELECT value FROM suppression")}


def set_suppressed(values):
    """Replace the list with these emails / domains."""
    clean = set()
    for v in values:
        v = str(v).strip().lower().removeprefix("http://").removeprefix("https://").removeprefix("www.").strip("/ ")
        if "." in v and " " not in v and len(v) <= 200:
            clean.add(v)
    with _lock, _conn() as c:
        c.execute("DELETE FROM suppression")
        c.executemany("INSERT INTO suppression(value) VALUES(?)", [(v,) for v in sorted(clean)])
    return clean


def set_signals(vids, domain, found):
    """Save freshly checked buying signals with the company's other facts."""
    with _lock, _conn() as c:
        rows = c.execute(f"SELECT version_id, details FROM companies WHERE domain=? AND version_id IN ({_q(len(vids))})",
                         [domain] + list(vids)).fetchall()
        for r in rows:
            try:
                facts = json.loads(r["details"] or "{}")
            except ValueError:
                facts = {}
            facts["signals"] = found
            c.execute("UPDATE companies SET details=? WHERE domain=? AND version_id=?",
                      (json.dumps(facts, ensure_ascii=False), domain, r["version_id"]))
