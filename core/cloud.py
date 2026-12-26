# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Online mode: Supabase sign-in, and each user's data saved to Supabase.

Off unless SUPABASE_URL and SUPABASE_KEY are set, so the app on your own computer works as before.
How it works: every signed-in user gets a private workspace (their own working database file). It is filled from
Supabase when they sign in and changes are written back. Supabase row level security (supabase/schema.sql) lets a
user read and write only their own rows, so this needs only the PUBLIC key - never the secret one."""
import base64, contextvars, hashlib, json, os, tempfile, threading, time

import requests

from . import db, dork, errors, pipeline, tracking


def _load_env_file():
    path = os.path.join(errors.BASE, ".env")
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env_file()
URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
KEY = os.environ.get("SUPABASE_KEY", "").strip()
ENABLED = bool(URL and KEY)
WORKDIR = os.environ.get("LEADSCOUT_WORKDIR") or os.path.join(tempfile.gettempdir(), "leadscout-cloud")
TABLES = {"projects": ("id",), "versions": ("id",), "companies": ("version_id", "domain"), "people": ("id",),
          "suppression": ("value",), "lead_status": ("project_id", "key"), "dork_leads": ("id",)}


def _is_secret_key(key):
    if key.startswith("sb_secret_"):
        return True
    try:
        part = key.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("role") == "service_role"
    except Exception:
        return False


if ENABLED and _is_secret_key(KEY):
    raise SystemExit("SUPABASE_KEY is a SECRET key. Use the publishable (anon) key instead: the secret key ignores all access rules.")


class CloudError(Exception):
    pass


def allowed(email):
    """LEADSCOUT_ALLOWED_EMAILS: comma separated addresses or @domains. Empty = anyone may sign up."""
    rules = [x.strip().lower() for x in os.environ.get("LEADSCOUT_ALLOWED_EMAILS", "").split(",") if x.strip()]
    email = email.strip().lower()
    return not rules or any(email.endswith(r) if r.startswith("@") else email == r for r in rules)


def _call(method, path, token=None, **kw):
    headers = {"apikey": KEY, **kw.pop("headers", {})}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        r = requests.request(method, URL + path, headers=headers, timeout=20, **kw)
    except requests.RequestException as e:
        raise CloudError(f"Supabase could not be reached ({type(e).__name__}).")
    if r.status_code >= 400:
        try:
            d = r.json()
            said = d.get("msg") or d.get("error_description") or d.get("message") or d.get("error")
        except ValueError:
            said = ""
        err = CloudError(said or f"Supabase answered {r.status_code}.")
        err.status = r.status_code
        raise err
    return r.json() if r.content else None


def sign_up(email, password, details):
    """Create the account after the emailed code was entered, and return a signed-in session."""
    try:
        d = _call("POST", "/auth/v1/signup", json={"email": email, "password": password, "data": details}) or {}
    except CloudError as e:
        if "already registered" not in str(e).lower():
            raise
        d = {}
    if d.get("access_token"):
        return d
    try:  # the address already had an account: the same password simply signs in
        return sign_in(email, password)
    except CloudError as e:
        if "not confirmed" in str(e).lower():
            raise CloudError("The owner must turn off 'Confirm email' in Supabase (Authentication > Sign In / Providers).")
        raise CloudError("The account could not be created with this password. If you signed up before, "
                         "go to Sign in and use that password.")


def sign_in(email, password):
    return _call("POST", "/auth/v1/token?grant_type=password", json={"email": email, "password": password})


class Workspace:
    def __init__(self, session):
        user = session["user"]
        self.uid, self.email = user["id"], user.get("email", "")
        self.lock = threading.RLock()
        self.synced = {}  # (table, row key) -> fingerprint of what Supabase holds
        self.error = ""
        self._watching = False
        self.use_tokens(session)
        folder = os.path.join(WORKDIR, hashlib.sha256(self.uid.encode()).hexdigest()[:32])
        os.makedirs(folder, exist_ok=True)
        self.db_path = os.path.join(folder, "leads.db")
        self.profile_path = os.path.join(folder, "profile.json")
        self.state = {"profile": None, "job": pipeline.Job()}

    def use_tokens(self, s):
        self.access, self.refresh = s["access_token"], s.get("refresh_token", "")
        self.expires = time.time() + int(s.get("expires_in") or 3600)

    def _rest(self, method, query="", **kw):
        with self.lock:
            if time.time() > self.expires - 60:
                self.use_tokens(_call("POST", "/auth/v1/token?grant_type=refresh_token", json={"refresh_token": self.refresh}))
        return _call(method, "/rest/v1/leadscout_rows" + query, token=self.access, **kw)

    def save_details(self, details):
        """What the person told us on the sign-up form, readable in the Supabase Table Editor (tbl = account)."""
        try:
            self._rest("POST", "?on_conflict=user_id,tbl,pk", headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                       json=[{"user_id": self.uid, "tbl": "account", "pk": "details", "data": dict(details, email=self.email)}])
        except CloudError as e:
            errors.record("saving the account details", e)

    def record_login(self):
        try:
            _call("POST", "/rest/v1/leadscout_logins", token=self.access, json={"email": self.email},
                  headers={"Prefer": "return=minimal"})
        except CloudError as e:
            errors.record("saving the sign-in time", e)

    # ---------------- Supabase -> workspace ----------------
    def pull(self):
        rows, offset = [], 0
        while True:
            page = self._rest("GET", f"?select=tbl,pk,data&order=tbl,pk&limit=1000&offset={offset}")
            rows += page
            offset += len(page)
            if len(page) < 1000:
                break
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(self.db_path + suffix):
                os.remove(self.db_path + suffix)
        if os.path.exists(self.profile_path):
            os.remove(self.profile_path)
        token = db.use(self.db_path)
        try:
            db.init(), dork.init(), tracking.init()
            with db._lock, db._conn() as c:
                columns = {t: {r[1] for r in c.execute(f"PRAGMA table_info({t})")} for t in TABLES}
                for row in rows:
                    table, data = row["tbl"], row["data"]
                    if table == "profile":
                        with open(self.profile_path, "w", encoding="utf-8") as f:
                            json.dump(data, f)
                    elif table in TABLES and isinstance(data, dict):
                        names = [k for k in data if k in columns[table]]  # only real column names reach the SQL
                        values = [data[k] if isinstance(data[k], (str, int, float, type(None))) else json.dumps(data[k]) for k in names]
                        c.execute(f"INSERT OR REPLACE INTO {table}({','.join(names)}) VALUES({','.join('?' * len(names))})", values)
        finally:
            db.release(token)
        self.synced = {k: v[0] for k, v in self._snapshot().items()}

    # ---------------- workspace -> Supabase ----------------
    def _snapshot(self):
        out = {}

        def add(table, key, data):
            text = json.dumps(data, sort_keys=True, ensure_ascii=False)
            pk = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:40]
            out[(table, pk)] = (hashlib.sha256(text.encode()).hexdigest(), data)

        token = db.use(self.db_path)
        try:
            with db._lock, db._conn() as c:
                for table, keys in TABLES.items():
                    for r in c.execute(f"SELECT * FROM {table}"):
                        d = dict(r)
                        add(table, [d[k] for k in keys], d)
        finally:
            db.release(token)
        if os.path.exists(self.profile_path):
            with open(self.profile_path, encoding="utf-8") as f:
                add("profile", ["current"], json.load(f))
        return out

    def push(self):
        """Write what changed. Returns True when Supabase is up to date."""
        with self.lock:
            try:
                now = self._snapshot()
                stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                changed = [(k, v) for k, v in now.items() if self.synced.get(k) != v[0]]
                for i in range(0, len(changed), 500):
                    part = changed[i:i + 500]
                    self._rest("POST", "?on_conflict=user_id,tbl,pk",
                               json=[{"user_id": self.uid, "tbl": t, "pk": pk, "data": v[1], "updated_at": stamp} for (t, pk), v in part],
                               headers={"Prefer": "resolution=merge-duplicates,return=minimal"})
                    self.synced.update({k: v[0] for k, v in part})
                gone = [k for k in self.synced if k not in now]
                for table in {t for t, _ in gone}:
                    keys = [pk for t, pk in gone if t == table]
                    for i in range(0, len(keys), 100):
                        part = keys[i:i + 100]
                        self._rest("DELETE", f"?tbl=eq.{table}&pk=in.({','.join(part)})")
                        for pk in part:
                            self.synced.pop((table, pk), None)
                self.error = ""
                return True
            except Exception as e:
                errors.record("saving to Supabase", e)
                self.error = str(e)
                return False

    def watch_job(self):
        """While a search runs, save every few seconds, and once more when it ends."""
        if self._watching:
            return
        self._watching = True

        def loop():
            try:
                while self.state["job"].running:
                    time.sleep(8)
                    self.push()
                if not self.push():
                    self.state["job"].log("WARNING: the results are not saved to Supabase yet: " + self.error)
            finally:
                self._watching = False

        threading.Thread(target=loop, daemon=True).start()


_spaces = {}
_spaces_lock = threading.Lock()
_current = contextvars.ContextVar("leadscout_workspace", default=None)


def open_workspace(session):
    """Called at sign-in. A workspace already in memory is kept (it may have a search running)."""
    with _spaces_lock:
        uid = session["user"]["id"]
        space = _spaces.get(uid)
        if space:
            space.use_tokens(session)
            # pick up changes made from another copy of the app, but never over unsaved work or a running search
            if not space.state["job"].running and space.push():
                space.pull()
            return space
        space = Workspace(session)
        space.pull()  # if this fails the sign-in fails: never start empty over saved data
        _spaces[uid] = space
        return space


def find(uid):
    return _spaces.get(uid)


def activate(space):
    return _current.set(space), db.use(space.db_path)


def deactivate(tokens):
    _current.reset(tokens[0])
    db.release(tokens[1])


def current():
    return _current.get()
