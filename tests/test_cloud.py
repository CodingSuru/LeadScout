"""Online mode against a stand-in for Supabase that behaves like its sign-in and table API.
Runs in its own process settings: python -m pytest tests/test_cloud.py"""
import json, os, subprocess, sys, textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = textwrap.dedent(r'''
    import json, re, sys, uuid
    from urllib.parse import urlparse, parse_qs
    import requests
    users, rows, logins = {}, {}, []

    class R:
        def __init__(self, code, data=None):
            self.status_code, self._d = code, data
            self.content = b"" if data is None else json.dumps(data).encode()
        def json(self):
            return json.loads(self.content)

    def session(u):
        return {"access_token": "tok-" + u["id"], "refresh_token": "r-" + u["id"], "expires_in": 3600, "user": {"id": u["id"], "email": u["email"]}}

    def fake(method, url, headers=None, timeout=None, json=None, **kw):
        import json as J
        p = urlparse(url); q = {k: v[0] for k, v in parse_qs(p.query).items()}
        if p.path == "/auth/v1/signup":
            u = users[json["email"]] = {"id": str(uuid.uuid4()), "email": json["email"], "pw": json["password"]}
            return R(200, session(u))
        if p.path == "/auth/v1/token":
            u = users.get(json.get("email"))
            return R(200, session(u)) if u and u["pw"] == json["password"] else R(400, {"error_description": "Invalid login credentials"})
        uid = headers["Authorization"].split("tok-")[1]        # row level security: only the caller's rows
        if p.path == "/rest/v1/leadscout_logins":
            logins.append(uid); return R(201)
        assert p.path == "/rest/v1/leadscout_rows", p.path
        if method == "GET":
            mine = sorted((k, v) for k, v in rows.items() if k[0] == uid)
            off, lim = int(q.get("offset", 0)), int(q.get("limit", 1000))
            return R(200, [{"tbl": k[1], "pk": k[2], "data": J.loads(v)} for k, v in mine][off:off + lim])
        if method == "POST":
            for r in json:
                assert r["user_id"] == uid
                rows[(uid, r["tbl"], r["pk"])] = J.dumps(r["data"])
            return R(201)
        if method == "DELETE":
            tbl = q["tbl"][3:]
            for pk in q["pk"][4:-1].split(","):
                rows.pop((uid, tbl, pk), None)
            return R(204)

    requests.request = fake
    sys.path.insert(0, ".")
    import app as A
    from core import cloud

    def client():
        return A.app.test_client()
    def post(c, url, body):
        return c.post(url, json=body)

    anon = client()
    assert anon.get("/").status_code == 302
    assert anon.get("/api/lead_list").status_code == 401
    assert anon.get("/healthz").status_code == 200 and anon.get("/login").status_code == 200
    assert anon.get("/", headers={"Host": "evil.example"}).status_code == 403

    alice, bob = client(), client()
    assert post(alice, "/api/auth/signup", {"email": "alice@ok.test", "password": "correct-horse"}).status_code == 200
    assert post(bob, "/api/auth/signup", {"email": "bob@ok.test", "password": "battery-staple"}).status_code == 200
    assert post(client(), "/api/auth/signup", {"email": "eve@bad.test", "password": "password123"}).status_code == 403
    assert post(client(), "/api/auth/login", {"email": "alice@ok.test", "password": "wrong-password"}).status_code == 400
    assert "Sign out" in alice.get("/").get_data(as_text=True)

    answer = {"product": {"name": "DemoTool"}, "target_companies": {"industries": ["software company"], "cities": ["Pune"]},
              "target_roles": ["Founder"], "discovery_queries": ["software company {city}"]}
    r = post(alice, "/api/profile", {"text": json.dumps(answer)})
    assert r.status_code == 200, r.get_json()
    assert bob.get("/api/profile").get_json()["summary"] is None          # separate profiles
    r = post(alice, "/api/dork/paste", {"text": "Contact us sales@acme-soft.example +91 98765 43210"})
    assert r.get_json()["added"] >= 1, r.get_json()
    post(alice, "/api/suppression", {"values": ["blocked.example"]})
    assert alice.get("/api/dork/leads").get_json()["counts"]["pending"] >= 1
    assert bob.get("/api/dork/leads").get_json()["counts"]["pending"] == 0  # separate data
    assert bob.get("/api/projects").get_json()["projects"] == []
    tables = {k[1] for k in rows}
    assert {"projects", "versions", "dork_leads", "suppression", "profile"} <= tables, tables

    # server restart: memory gone, everything comes back from "Supabase"
    cloud._spaces.clear()
    assert alice.get("/api/projects").status_code == 401
    assert post(alice, "/api/auth/login", {"email": "alice@ok.test", "password": "correct-horse"}).status_code == 200
    assert len(alice.get("/api/projects").get_json()["projects"]) == 1
    assert alice.get("/api/dork/leads").get_json()["counts"]["pending"] >= 1
    assert alice.get("/api/profile").get_json()["summary"]
    assert alice.get("/api/suppression").get_json()["values"] == ["blocked.example"]

    # a search runs in its own threads and must write to the right user's data, then save it
    import time
    from concurrent.futures import ThreadPoolExecutor
    from core import db
    def fake_run(profile, opts, job, vid, vis, known, after=None):
        with ThreadPoolExecutor(2) as ex:
            ex.submit(db.bind(db.save_company), dict(version_id=vid, domain="found.example", name="Found Co", fit=80, reasons="", size_hint="",
                      geo="", phone="", inboxes="", status="qualified", source_url="")).result()
        job.running = False
    A.pipeline.run = fake_run
    assert post(alice, "/api/start", {"new_name": "Search list"}).status_code == 200
    for _ in range(100):
        if any(k[1] == "companies" for k in rows):
            break
        time.sleep(0.3)
    assert any(k[1] == "companies" for k in rows)
    post(bob, "/api/auth/login", {"email": "bob@ok.test", "password": "battery-staple"})  # signed out by the restart
    assert bob.get("/api/projects").get_json()["projects"] == []

    # deleting also deletes online
    for p in alice.get("/api/projects").get_json()["projects"]:
        assert alice.delete(f"/api/projects/{p['id']}").status_code == 200
    assert not [k for k in rows if k[1] in ("projects", "versions", "dork_leads", "companies")]
    assert logins and post(alice, "/api/auth/logout", {}).status_code == 200
    assert alice.get("/api/projects").status_code == 401
    print("ONLINE MODE OK")
''')


def test_online_mode(tmp_path):
    env = dict(os.environ, SUPABASE_URL="https://stand-in.supabase.test", SUPABASE_KEY="sb_publishable_test",
               LEADSCOUT_ALLOWED_EMAILS="@ok.test", LEADSCOUT_WORKDIR=str(tmp_path / "work"), LEADSCOUT_DB=str(tmp_path / "a.db"),
               LEADSCOUT_LOG=str(tmp_path / "a.log"), LEADSCOUT_SETTINGS=str(tmp_path / "s.json"), LEADSCOUT_REPORT="0")
    r = subprocess.run([sys.executable, "-B", "-c", SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=200)
    assert r.returncode == 0 and "ONLINE MODE OK" in r.stdout, r.stdout[-2000:] + r.stderr[-3000:]
