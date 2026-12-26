# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import json, os, secrets, sys, threading, time, re, socket, webbrowser
from urllib.parse import urlparse

from flask import Flask, g, jsonify, redirect, render_template, request, send_file, session
from werkzeug.exceptions import HTTPException

from core import cloud, localauth, signup, about, api_search, card, report, signals, tracking, db, dork, errors, export, health, need, options, pipeline, present, profile as prof, providers as prv, verify

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILE_PATH = os.path.join(BASE, "profile.json")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # profiles are small; refuse absurd uploads
app.secret_key = os.environ.get("LEADSCOUT_SECRET") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER_EXTERNAL_HOSTNAME") or os.environ.get("LEADSCOUT_HOSTS")))

try:
    db.init()
    dork.init()
    tracking.init()
except Exception as _e:  # cannot work without the database: say exactly what is wrong
    errors.record("opening the database", _e)
    print(f"\nLeadScout cannot open its database ({db.path()}):\n  {type(_e).__name__}: {_e}\n"
          "Close any other LeadScout window or program using leads.db, or move/rename leads.db and start again.\n", file=sys.stderr)
    raise SystemExit(1)

_local = {"profile": None, "job": pipeline.Job()}


class _State:
    """The profile and running search: one for this computer, or one per signed-in user online."""
    def _now(self):
        space = cloud.current()
        return space.state if space else _local

    def __getitem__(self, key):
        return self._now()[key]

    def __setitem__(self, key, value):
        self._now()[key] = value


state = _State()
health.start_background()


def _profile_path():
    space = cloud.current()
    return space.profile_path if space else PROFILE_PATH


def _save_profile(p):
    """Write profile.json safely (temp file + replace) so a crash can never leave a half-written file."""
    try:
        path = _profile_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(p, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception as e:
        errors.record("saving profile.json", e)  # the profile still works in memory


def _load_profile():
    if not os.path.exists(_profile_path()):
        return
    try:
        with open(_profile_path(), encoding="utf-8") as f:
            p = prof.normalize(json.load(f))
        state["profile"] = p if p["target_roles"] else None
    except Exception as e:
        errors.record("reading profile.json (it will be ignored; load your profile again)", e)


if not cloud.ENABLED:
    _load_profile()


# ---------------- helpers ----------------
def body():
    """Request JSON as a dict, whatever was sent (never raises)."""
    d = request.get_json(force=True, silent=True)
    return d if isinstance(d, dict) else {}


def to_int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def tiers():
    t = request.args.get("tier", "AB")
    return "".join(x for x in t if x in "ABC") or "AB"


def vids():
    """Versions whose data is visible: this version + older ones of the same project (or this one only)."""
    v = request.args.get("v", type=int)
    if not v or not db.get_version(v):
        return None, []
    return v, db.visible(v, only=request.args.get("only") == "1")


# ---------------- only LeadScout's own page may talk to the app ----------------
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
# A public address is accepted only when sign-in is on, so the app can never be online without a password.
if cloud.ENABLED:
    LOCAL_HOSTS |= {h.strip().lower() for h in (os.environ.get("LEADSCOUT_HOSTS", "") + ","
                    + os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")).split(",") if h.strip()}


@app.before_request
def only_local_page():
    """Stops other websites open in your browser from reading your leads or starting searches that spend your
    API credits (cross-site requests and DNS rebinding)."""
    host = request.host.rsplit(":", 1)[0] if not request.host.endswith("]") else request.host
    if host.lower() not in LOCAL_HOSTS:
        return jsonify(error="LeadScout does not answer on this address."), 403
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc.lower() != request.host.lower():
            return jsonify(error="Request blocked: it did not come from the LeadScout page."), 403
        if request.method == "POST" and not request.is_json:
            return jsonify(error="Request blocked: send JSON."), 415


# ---------------- online mode: sign in with Supabase ----------------
OPEN_PATHS = ("/login", "/healthz", "/static/", "/api/auth/")


@app.before_request
def require_sign_in():
    if request.path.startswith(OPEN_PATHS):
        return
    if not cloud.ENABLED:  # your own computer: sign in once
        if localauth.needed():
            if request.path.startswith(("/api", "/export")):
                return jsonify(error="Please sign in.", login=True), 401
            return redirect("/login")
        return
    space = cloud.find(session.get("uid"))
    if not space:  # not signed in, or the server restarted
        if request.path.startswith(("/api", "/export")):
            return jsonify(error="Please sign in again.", login=True), 401
        return redirect("/login")
    g.tokens = cloud.activate(space)


@app.after_request
def save_to_supabase(response):
    space = cloud.current()
    if space and request.method in ("POST", "DELETE", "PUT") and response.status_code < 400:
        if space.state["job"].running:
            space.watch_job()
        elif not space.push():
            response.headers["X-LeadScout-Unsaved"] = "1"
    return response


@app.teardown_request
def leave_workspace(_error=None):
    if "tokens" in g:
        cloud.deactivate(g.pop("tokens"))


@app.get("/healthz")
def healthz():
    return "ok"


@app.get("/login")
def login_page():
    if not cloud.ENABLED:
        if not localauth.needed():
            return redirect("/")
        return render_template("local_login.html", about=about, site=localauth.SITE)
    if cloud.find(session.get("uid")):
        return redirect("/")
    return render_template("login.html", about=about)


def _sign_in_to(space):
    """Remember the signed-in user in this browser and load their search plan."""
    tokens = cloud.activate(space)
    try:
        if not state["job"].running:
            _load_profile()
    finally:
        cloud.deactivate(tokens)
    space.record_login()
    session.clear()
    session["uid"] = space.uid
    return jsonify(ok=True)


def _site():
    local = request.host.startswith(("127.0.0.1", "localhost"))
    return ("http://" if local else "https://") + request.host


@app.post("/api/auth/<action>")
def auth(action):
    if not cloud.ENABLED and action == "logout":
        localauth.sign_out()
        return jsonify(ok=True)
    if not cloud.ENABLED and action == "login":
        b = body()
        problem = localauth.sign_in(str(b.get("email") or "").strip().lower()[:200], str(b.get("password") or "")[:200])
        return (jsonify(error=problem), 400) if problem else jsonify(ok=True)
    if not cloud.ENABLED or action not in ("login", "signup", "verify", "resend", "logout"):
        return jsonify(error="Not found."), 404
    if action == "logout":
        space = cloud.find(session.get("uid"))
        if space:
            space.push()
        session.clear()
        return jsonify(ok=True)
    b = body()
    email, password = str(b.get("email") or "").strip().lower()[:200], str(b.get("password") or "")[:200]
    pid = str(b.get("id") or "")[:60]
    try:
        if action == "resend":
            signup.resend(pid, _site())
            return jsonify(message="A new code is on its way.")
        if action == "verify":
            email, password, details = signup.check(pid, b.get("code") or "")
            space = cloud.open_workspace(cloud.sign_up(email, password, details))
            space.save_details(details)
            return _sign_in_to(space)
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(password) < 8:
            return jsonify(error="Enter a valid email and a password of at least 8 characters."), 400
        if not cloud.allowed(email):
            return jsonify(error="This email is not on the access list. Ask the owner to add it."), 403
        if action == "signup":
            details = {k: " ".join(str(b.get(k) or "").split())[:n] for k, n in (("name", 80), ("profession", 80), ("purpose", 500))}
            if not all(details.values()):
                return jsonify(error="Fill in your name, profession and purpose."), 400
            return jsonify(verify=True, id=signup.start(email, password, details, _site()))
        return _sign_in_to(cloud.open_workspace(cloud.sign_in(email, password)))
    except (cloud.CloudError, signup.SignupError) as e:
        return jsonify(error=str(e)), 400


# ---------------- errors: always a clear JSON answer, never a raw crash page ----------------
@app.errorhandler(Exception)
def on_error(e):
    is_api = request.path.startswith(("/api", "/export"))
    if isinstance(e, HTTPException):
        code, msg, detail = e.code or 500, e.description or e.name, ""
    else:
        errors.record(f"{request.method} {request.path}", e)
        code, msg = 500, "Something went wrong on the server. The details were saved in leadscout.log."
        detail = f"{type(e).__name__}: {e}"
    if is_api:
        return jsonify(error=msg, detail=detail, where=request.path), code
    return (f"<h3>LeadScout: {msg}</h3><p>{detail}</p><p><a href='/'>Back to LeadScout</a></p>"), code


@app.get("/api/errors")
def get_errors():
    if cloud.ENABLED:  # the log is shared by all users of the server
        return jsonify(errors=[], log_file="")
    return jsonify(errors=errors.recent(50), log_file=errors.LOG_PATH)


@app.get("/")
def index():
    space = cloud.current()
    return render_template("index.html", about=about, max_queries=dork.MAX_QUERIES, user=space.email if space else localauth.email())


# ---------------- dork search: finds that the user reviews by hand ----------------
def _list(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


@app.get("/api/dork/defaults")
def dork_defaults():
    p = state["profile"] or {}
    return jsonify(industry=(p.get("industries") or [""])[0], location=(p.get("cities") or [""])[0],
                   roles=", ".join((p.get("target_roles") or ["Founder", "CEO", "CTO"])[:4]))


def _dork_queries(b):
    return dork.build(str(b.get("industry") or "")[:120], str(b.get("location") or "")[:80], _list(b.get("roles"))[:6],
                      [k for k in b.get("kinds") or [] if k in dork.KINDS])


@app.post("/api/dork/build")
def dork_build():
    q = _dork_queries(body())
    return (jsonify(queries=q) if q else (jsonify(error="Enter a company type and pick at least one thing to find."), 400))


@app.post("/api/dork/paste")
def dork_paste():
    b = body()
    region = (state["profile"] or {}).get("default_phone_region", "IN")
    found = dork.from_pasted(b.get("text", ""), region)
    added, vid = 0, None
    if found:
        vid = _project_version(b.get("project_id"))
        added = dork.add(found, "pasted", db.project_of_version(vid))
    return jsonify(found=len(found), added=added, version_id=vid)


@app.get("/api/dork/leads")
def dork_leads():
    status = request.args.get("status", "pending")
    everything = dork.rows(project_id=request.args.get("project", type=int))
    counts = {s: sum(x["status"] == s for x in everything) for s in ("pending", "approved", "rejected")}
    shown = need.when_where([dict(x, source="dork") for x in everything if x["status"] == status],
                            {k: v for k, v in request.args.items() if k != "source"})
    return jsonify(leads=shown, counts=counts)


@app.post("/api/dork/leads/<int:lid>")
def dork_update(lid):
    b = body()
    b.pop("email_check", None)  # only a real check may set this
    dork.update(lid, b)
    return jsonify(ok=True)


@app.post("/api/dork/leads/<int:lid>/check")
def dork_check(lid):
    lead = next((x for x in dork.rows() if x["id"] == lid), None)
    if not lead or not lead["email"]:
        return jsonify(error="This item has no email to check."), 400
    opts = options.clean(body().get("opts"))
    result = pipeline.prv.Providers(opts).verify(lead["email"]) or verify.check(lead["email"], opts["hunter_key"], opts["socks_proxy"])
    label = present.LABEL.get(result[0], "Not verified")
    dork.update(lid, {"email_check": label})
    return jsonify(status=label, detail=result[1])


@app.post("/api/dork/clear")
def dork_clear():
    status = body().get("status")
    if status not in ("pending", "rejected"):
        return jsonify(error="Only pending or rejected items can be cleared."), 400
    dork.clear(status, to_int(body().get("project_id")))
    return jsonify(ok=True)


@app.get("/export-dork.<fmt>")
def export_dork(fmt):
    rows = dork.rows("approved")
    if fmt not in ("csv", "xlsx"):
        return jsonify(error="Unknown format."), 404
    if not rows:
        return jsonify(error="Approve at least one item first."), 400
    buf = export.dork_file(rows, fmt)
    return send_file(buf, as_attachment=True, download_name=f"leadscout_dork_approved.{fmt}")


# ---------------- feedback (saved on this computer only) ----------------
FEEDBACK_PATH = os.environ.get("LEADSCOUT_FEEDBACK", os.path.join(BASE, "feedback.jsonl"))


@app.post("/api/contact")
def contact():
    b = body()
    name, email = str(b.get("name") or "").strip()[:100], str(b.get("email") or "").strip()[:200]
    text, kind = str(b.get("message") or "").strip()[:4000], str(b.get("kind") or "Question")[:30]
    if not name or not text or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(error="Enter your name, a valid email and a message."), 400
    ok, said = report.send(f"{about.APP} contact: {kind}", {"name": name, "email": email, "type": kind, "message": text})
    if not ok:  # never lose what the user wrote
        with open(FEEDBACK_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"name": name, "email": email, "kind": kind, "message": text}, ensure_ascii=False) + "\n")
        return jsonify(error=f"Not sent. {said} A copy is saved on this computer."), 502
    return jsonify(ok=True)


@app.route("/api/reporting", methods=["GET", "POST"])
def reporting():
    if request.method == "POST" and not cloud.ENABLED:  # online, the server owner decides
        report.set_enabled(body().get("on"))
    return jsonify(on=report.enabled())


@app.post("/api/client-error")
def client_error():
    errors.record("screen", detail=str(body().get("message") or "")[:300])
    return jsonify(ok=True)


# ---------------- profile ----------------
@app.get("/api/prompt")
def get_prompt():
    return jsonify(prompt=prof.load_prompt())


@app.get("/api/dork/from-profile")
def dork_from_profile():
    p = state["profile"]
    return jsonify(queries=dork.profile_queries(p) if p else [])


@app.post("/api/profile")
def set_profile():
    try:
        p = prof.parse(str(body().get("text", "")))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    state["profile"] = p
    _save_profile(p)
    return jsonify(summary=prof.summary(p))


@app.get("/api/profile")
def get_profile():
    p = state["profile"]
    return jsonify(summary=prof.summary(p) if p else None)


# ---------------- projects / versions ----------------
@app.get("/api/projects")
def list_projects():
    return jsonify(projects=db.projects(), running=state["job"].vid if state["job"].running else None)


@app.delete("/api/projects/<int:pid>")
def delete_project(pid):
    job = state["job"]
    if job.running and db.project_of_version(job.vid) == pid:
        return jsonify(error="A search is running for these leads. Stop it first."), 400
    db.delete_project(pid)
    dork.delete_project(pid)
    tracking.delete_project(pid)
    return jsonify(ok=True)


@app.get("/api/version/<int:vid>")
def version_info(vid):
    v = db.get_version(vid)
    if not v:
        return jsonify(error="Not found"), 404
    included = db.visible(vid)
    nums = {p["id"]: p["number"] for pr in db.projects() if pr["id"] == v["project_id"] for p in pr["versions"]}
    p = v["profile"]  # already normalized by the database layer, so older saved profiles open fine
    summ = None
    if p and p.get("target_roles"):
        try:
            summ = prof.summary(p)
        except Exception as e:  # the version must still open even if its profile summary cannot be built
            errors.record(f"profile summary of version {vid}", e)
    return jsonify(id=vid, project=v["project"], project_id=v["project_id"], number=v["number"], latest=v["latest"],
                   created=v["created"], included=[nums[i] for i in included if i in nums], profile=summ)


@app.post("/api/version/<int:vid>/use-profile")
def use_profile(vid):
    v = db.get_version(vid)
    if not v or not v["profile"].get("target_roles"):
        return jsonify(error="This version has no saved profile."), 400
    state["profile"] = v["profile"]
    _save_profile(v["profile"])
    return jsonify(summary=prof.summary(v["profile"]))


# ---------------- run ----------------
@app.post("/api/start")
def start():
    job = state["job"]
    if job.running:
        return jsonify(error="A search is already running."), 400
    if not state["profile"]:
        return jsonify(error="Paste the AI answer first (box 3 on Auto search)."), 400
    b = body()
    mode = b.get("mode") or ("existing_version" if b.get("version_id") else "new_version" if b.get("project_id") else "new_project")
    try:
        if mode == "existing_version":
            vid = to_int(b.get("version_id"))
            if not db.get_version(vid):
                return jsonify(error="Version not found."), 404
            db.update_version_profile(vid, state["profile"])  # the version now reflects the profile used last
        elif mode == "new_version":
            pid = to_int(b.get("project_id"))
            if not db.project_exists(pid):
                return jsonify(error="Lead list not found."), 404
            vid = db.create_version(pid, state["profile"])
        else:
            vid = db.create_version(db.create_project(b.get("new_name")), state["profile"])
    except ValueError as e:
        return jsonify(error=str(e)), 400
    vis, known = db.visible(vid), db.project_version_ids(vid)
    job.begin(vid, vis, known)
    opts = options.clean(b.get("opts"))
    for k in prv.KEYS:  # auto search is the free method; API keys are only used by API search
        opts[k] = ""
    profile = state["profile"]
    return _launch(job, pipeline.run, (profile, opts, job, vid, vis, known, lambda j: _switch_to_dork(j, profile, opts, vid)), vid)


def _launch(job, target, args, vid):
    try:
        threading.Thread(target=db.bind(target), args=args, daemon=True).start()
    except Exception as e:  # could not even start: never leave the app 'busy'
        job.running = False
        errors.record("starting the search", e)
        return jsonify(error="The search could not be started.", detail=str(e)), 500
    return jsonify(ok=True, version_id=vid)


def _switch_to_dork(job, profile, opts, vid):
    """Auto search delivered nothing: run dork search and tell the user why."""
    reason = pipeline.fallback_reason(job)
    if not reason:
        return
    queries = dork.profile_queries(profile)
    if not queries:
        return
    job.notice = {"id": int(time.time()), "reason": reason, "running": True, "found": 0}
    job.log(f"SWITCHING TO DORK SEARCH because {reason}.")
    run = dork.Run(log=job.log, should_stop=lambda: job.stop, project_id=db.project_of_version(vid))
    run.work(queries, opts, profile.get("default_phone_region") or "IN")
    job.notice = dict(job.notice, running=False, found=run.added)


@app.post("/api/api-search")
def start_api_search():
    job = state["job"]
    if job.running:
        return jsonify(error="A search is already running."), 400
    b = body()
    opts = options.clean(b.get("opts"))
    domains = api_search.to_domains(str(b.get("domains") or "").replace(",", " ").split())
    industry, place = str(b.get("industry") or "").strip()[:120], str(b.get("location") or "").strip()[:80]
    problem = api_search.check(opts, domains)
    if not problem and not domains and not industry:
        problem = "Enter a company type, or type company websites."
    if problem:
        return jsonify(error=problem), 400
    profile = state["profile"] or {}
    vid = _project_version(b.get("project_id"), b.get("new_name") or "My leads")
    known = db.project_version_ids(vid)
    job.begin(vid, db.visible(vid), known)
    return _launch(job, api_search.run, (opts, job, vid, known, industry, place, domains, profile.get("target_roles"),
                                         profile.get("default_phone_region") or "IN", profile.get("exclude_domains") or []), vid)


def _project_version(project_id, name="My leads"):
    """Latest version id of the chosen project; the project is created when needed."""
    everything = db.projects()
    project = next((p for p in everything if p["id"] == to_int(project_id)), None) \
        or next((p for p in everything if p["name"].lower() == str(name).strip().lower()), None)
    if project and project["versions"]:
        return project["versions"][0]["id"]
    pid = project["id"] if project else db.create_project(name)
    return db.create_version(pid, state["profile"] or {})


@app.post("/api/stop")
def stop():
    state["job"].stop = True
    return jsonify(ok=True)


@app.get("/api/status")
def status():
    j = state["job"]
    finds = dork.rows()
    return jsonify(running=j.running, vid=j.vid, stats=j.stats, logs=j.logs[-80:], error_count=errors.count(),
                   notice=j.notice, review=sum(x["status"] == "pending" for x in finds))


# ---------------- results ----------------
@app.get("/api/leads")
def leads():
    v, ids = vids()
    rows = present.decision_rows(db.people(ids, tiers())) if ids else []
    return jsonify(leads=need.apply(rows, request.args), meta=need.counts(rows))


@app.get("/api/lead_list")
def lead_list():
    v, ids = vids()
    rows = _all_leads(v, ids) if ids else []
    shown = sorted(need.apply(rows, request.args), key=lambda r: present.GROUP_ORDER[r["group"]])
    return jsonify(leads=shown, summary=present.lead_summary(shown))


def _all_leads(v, ids):
    """Auto and API leads plus the dork finds you approved."""
    pid = db.project_of_version(v)
    return tracking.annotate(present.lead_rows(db.people(ids, "ABC")) + dork.as_leads(pid), pid)


@app.post("/api/track")
def track():
    b = body()
    pid, key = to_int(b.get("project_id")), str(b.get("key") or "")[:300]
    if not pid or "|" not in key:
        return jsonify(error="Pick a lead first."), 400
    try:
        return jsonify(tracking.save(pid, key, status=b.get("status"), note=b.get("note"), follow_up=b.get("follow_up")))
    except ValueError as e:
        return jsonify(error=str(e)), 400


@app.get("/api/follow-ups")
def follow_ups():
    v = request.args.get("v", type=int)
    ids = db.visible(v) if v else []
    leads = _all_leads(v, ids) if ids else []
    return jsonify(leads=sorted((x for x in leads if x["due"]), key=lambda x: x["follow_up"]))


@app.get("/api/card")
def lead_card():
    v = request.args.get("v", type=int)
    ids = db.visible(v) if v else []
    domain, name = request.args.get("domain", ""), request.args.get("name", "")
    if not ids or not (domain or name):
        return jsonify(error="Lead not found."), 404
    company = next((c for c in present.company_rows(db.companies(ids, "qualified")) if c["domain"] == domain), {})
    return jsonify(card.build(domain, name, company, _all_leads(v, ids)))


@app.post("/api/signals")
def check_signals():
    b = body()
    v, domain = to_int(b.get("v")), str(b.get("domain") or "")
    ids = db.visible(v) if v else []
    if not ids or domain not in {c["domain"] for c in db.companies(ids, "qualified")}:
        return jsonify(error="Signals can only be checked for a company in your results."), 400
    found = signals.check_company(domain, tuple((state["profile"] or {}).get("exclude_domains") or []))
    if found is None:
        return jsonify(error="The company website could not be opened."), 502
    db.set_signals(ids, domain, found)
    return jsonify(signals=found)


@app.get("/api/guessed")
def guessed():
    v, ids = vids()
    rows = need.when_where(present.guessed_rows(db.people(ids, "ABC")), request.args) if ids else []
    return jsonify(guessed=rows, summary=present.guessed_summary(rows))


@app.post("/api/verify")
def verify_now():
    job = state["job"]
    if job.running:
        return jsonify(error="A search or verification is already running."), 400
    b = body()
    v = to_int(b.get("v"))
    if not db.get_version(v):
        return jsonify(error="No leads yet. Run a search first."), 400
    job.begin(v, db.visible(v))
    try:
        threading.Thread(target=db.bind(pipeline.verify_only), args=(job, v, options.clean(b.get("opts"))), daemon=True).start()
    except Exception as e:
        job.running = False
        errors.record("starting verification", e)
        return jsonify(error="Verification could not be started.", detail=str(e)), 500
    return jsonify(ok=True)


@app.get("/api/health")
def get_health():
    return jsonify(health.report())


@app.post("/api/health/recheck")
def recheck_health():
    health.recheck_port()
    return jsonify(ok=True)


@app.get("/api/companies")
def companies():
    v, ids = vids()
    status = request.args.get("status", "qualified")
    rows = present.company_rows(db.companies(ids, status)) if ids else []
    if status == "qualified":
        return jsonify(companies=need.apply(rows, request.args, company=True), meta=need.counts(rows, company=True))
    return jsonify(companies=need.when_where(rows, request.args))


@app.get("/api/suppression")
def get_suppression():
    return jsonify(values=sorted(db.suppressed()))


@app.post("/api/suppression")
def set_suppression():
    values = body().get("values")
    if not isinstance(values, list):
        return jsonify(error="Send a list of emails or domains."), 400
    return jsonify(values=sorted(db.set_suppressed(values[:20000])))


@app.post("/api/clear")
def clear():
    v = to_int(body().get("v"))
    if v and db.get_version(v):
        db.clear_version(v)
    return jsonify(ok=True)


@app.delete("/api/leads/<int:pid>")
def delete(pid):
    db.delete_person(pid)
    return jsonify(ok=True)


def _lead_list(v, ids):
    rows = need.apply(_all_leads(v, ids), request.args)
    return sorted(rows, key=lambda r: present.GROUP_ORDER[r["group"]])


def _file_name(info):
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in info["project"]) or "leads"
    return f"{safe}_v{info['number']}"


@app.get("/export.csv")
def export_csv():
    v, ids = vids()
    if not ids:
        return jsonify(error="No leads yet. Run a search first."), 400
    return send_file(export.to_csv(_lead_list(v, ids)), as_attachment=True,
                     download_name=f"{_file_name(db.get_version(v))}.csv", mimetype="text/csv")


@app.get("/export.xlsx")
def export_xlsx():
    v, ids = vids()
    if not ids:
        return jsonify(error="No leads yet."), 400
    info = db.get_version(v)
    buf = export.to_xlsx(need.apply(present.decision_rows(db.people(ids, tiers())), request.args),
                         need.apply(present.company_rows(db.companies(ids, "qualified")), request.args, company=True),
                         need.when_where(db.companies(ids, "rejected") + db.companies(ids, "no_contact") + db.companies(ids, "no_match"), request.args),
                         need.parse(request.args), need.when_where(present.guessed_rows(db.people(ids, "ABC")), request.args),
                         _lead_list(v, ids))
    return send_file(buf, as_attachment=True, download_name=f"{_file_name(info)}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


if __name__ == "__main__":
    print(f"{about.CREDIT}\n{about.COPYRIGHT}")
    try:
        port = int(os.environ.get("LEADSCOUT_PORT") or 5000)
    except ValueError:
        port = 5000
    url = f"http://127.0.0.1:{port}"
    with socket.socket() as probe:  # Windows would let a second copy share the port, and the old one would answer
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            print(f"Something is already running at {url} - probably another LeadScout window.\n"
                  "Close it first, or set LEADSCOUT_PORT to another number.")
            raise SystemExit(1)
    print(f"LeadScout is starting. Open {url}  (problems are written to {errors.LOG_PATH})")
    if os.environ.get("LEADSCOUT_OPEN") == "1":
        threading.Timer(1.5, webbrowser.open, (url,)).start()
    app.run(host="127.0.0.1", port=port, debug=False)
