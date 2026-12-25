"""Offline tests: no internet, no real API keys. A throwaway database and log are used."""
import io, json, os, sys, tempfile

_tmp = tempfile.mkdtemp()
os.environ["LEADSCOUT_DB"] = os.path.join(_tmp, "test.db")
os.environ["LEADSCOUT_LOG"] = os.path.join(_tmp, "test.log")
os.environ["LEADSCOUT_FEEDBACK"] = os.path.join(_tmp, "feedback.jsonl")
os.environ["LEADSCOUT_SETTINGS"] = os.path.join(_tmp, "settings.json")
os.environ["LEADSCOUT_REPORT"] = "0"  # tests must never send anything to the creator
os.environ["SUPABASE_URL"] = ""  # these tests are for the on-your-computer mode, even if a .env file exists
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from openpyxl import load_workbook

import app as webapp
from core import crawl, db, details, emails as em, dork, errors, export, options, pipeline, profile as prof, providers, report, search, signals, tracking

PROFILE = prof.parse(json.dumps({
    "target_companies": {"industries": ["software development company"], "cities": ["Pune"], "countries": ["India"]},
    "company_signals": {"core": ["software development", "it services"], "reject": ["hospital"]},
    "target_roles": ["Founder", "CEO", "CTO"], "discovery_queries": ["software development company {city}"]}))

HOME = """<html lang="en"><head><title>Acme Soft | Software Development Company in Pune</title>
<meta name="description" content="Acme Soft is a software development and IT services company in Pune.">
<script type="application/ld+json">{"@type":"Organization","name":"Acme Soft","legalName":"Acme Soft Private Limited",
"foundingDate":"2014-02-01","numberOfEmployees":{"value":120},"address":{"@type":"PostalAddress",
"streetAddress":"5th Floor, Baner Road","addressLocality":"Pune","addressRegion":"Maharashtra","postalCode":"411045",
"addressCountry":"IN"}}</script></head><body><h1>Software development company</h1>
<a href="/team">Our team</a><a href="https://www.linkedin.com/company/acmesoft">in</a>
<a href="https://twitter.com/intent/tweet?x=1">share</a><a href="/careers">Careers</a>
<p>We build software for clients. CIN U72200PN2014PTC150000. GSTIN 27AAPFU0939F1ZV</p>
<a href="tel:+912067123456">Call</a> <a href="mailto:info@acmesoft.in">info@acmesoft.in</a> sales@acmesoft.in</body></html>"""
TEAM = """<html><body><div class="team"><div class="member"><h4>Amit Shah</h4><p>Founder</p>
<a href="mailto:amit.shah@acmesoft.in">mail</a><a href="https://www.linkedin.com/in/amitshah">li</a></div>
<div class="member"><h4>Ankit Shah</h4><p>CTO</p></div></div></body></html>"""


@pytest.fixture(autouse=True)
def fresh_db():
    if os.path.exists(db.DB_PATH):
        os.remove(db.DB_PATH)
    db.init()
    dork.init()


def crawl_one(monkeypatch, opts, prov_answers=None):
    pages = {"https://acmesoft.in": HOME, "https://acmesoft.in/team": TEAM}
    monkeypatch.setattr(crawl, "fetch", lambda url, block=(): pages.get(url))
    monkeypatch.setattr(em, "mx_hosts", lambda d: ["aspmx.l.google.com"])
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: None)
    monkeypatch.setattr(search, "run_query_full", lambda *a, **k: [])
    vid = db.create_version(db.create_project("t"), PROFILE)
    job = pipeline.Job()
    job.begin(vid, [vid])
    opts = options.clean(opts)
    job.prov = providers.Providers(opts, job.log)
    job.suppressed = db.suppressed()
    role_re = pipeline.pp.build_role_re(PROFILE["target_roles"])
    pipeline.process_company("acmesoft.in", "https://acmesoft.in/", PROFILE, dict(opts, ocr=False), job, role_re)
    return vid, job


def test_full_company_and_people_extraction(monkeypatch):
    vid, job = crawl_one(monkeypatch, {"enrich": False})
    company = webapp.present.company_rows(db.companies([vid], "qualified"))[0]
    assert company["city"] == "Pune" and company["postal_code"] == "411045"
    assert company["founded"] == "2014" and company["employees"] == "120"
    assert company["legal_name"] == "Acme Soft Private Limited"
    assert "CIN" in company["registration"] and "GSTIN" in company["registration"]
    assert company["company_linkedin"].endswith("/acmesoft") and "intent" not in company["social"]
    assert company["mail_provider"] == "Google Workspace" and "Landline" in company["all_phones"]
    assert "sales@acmesoft.in (Sales)" in company["all_emails"]
    people = {p["name"]: p for p in db.people([vid], "ABC")}
    assert set(people) == {"Amit Shah", "Ankit Shah"}
    assert people["Amit Shah"]["email"] == "amit.shah@acmesoft.in"
    assert people["Amit Shah"]["linkedin"].endswith("/amitshah")
    assert people["Amit Shah"]["confidence"] > people["Ankit Shah"]["confidence"]


def test_similar_names_stay_separate_and_variants_merge():
    def p(n):
        return dict(name=n, base=45, pages=1)
    names = lambda *n: len(pipeline.dedupe_people([p(x) for x in n]))
    assert names("Amit Shah", "Ankit Shah") == 2
    assert names("Raj Kumar", "Ram Kumar") == 2
    assert names("Jawaid Gadiwala", "Jawed Gadiwala") == 1
    assert names("Asim Rais", "Asim Rais Siddiqui") == 1


def test_accented_names():
    assert pipeline.pp.valid_name("José García")
    assert em.split_name("José García") == ("jose", "garcia")


class Reply:
    def __init__(self, data, code=200):
        self.data, self.status_code = data, code

    def json(self):
        return self.data


def fake_api(calls):
    def request(method, url, **kw):
        calls.append((method, url, kw))
        if "hunter.io/v2/domain-search" in url:
            return Reply({"data": {"emails": [{"first_name": "Priya", "last_name": "Nair", "position": "CEO",
                                               "value": "priya@acmesoft.in", "verification": {"status": "valid"}}]}})
        if "mixed_people" in url:
            return Reply({"people": []})
        if "organizations/enrich" in url:
            return Reply({"organization": {"industry": "information technology", "annual_revenue_printed": "5M"}})
        if "prospeo" in url:
            return Reply({"error": False, "person": {"email": {"email": "ankit.shah@acmesoft.in", "status": "VERIFIED"}}})
        if "zerobounce" in url:
            return Reply({"status": "invalid" if "amit" in kw["data"]["email"] else "valid"})
        raise AssertionError(url)
    return request


def test_own_api_keys_add_leads_and_verify(monkeypatch):
    calls = []
    monkeypatch.setattr(providers.requests, "request", fake_api(calls))
    keys = {"enrich": False, "hunter_key": "h", "apollo_key": "a", "prospeo_key": "p", "zerobounce_key": "z"}
    vid, job = crawl_one(monkeypatch, keys)
    people = {p["name"]: p for p in db.people([vid], "ABC")}
    assert people["Priya Nair"]["provider"] == "Hunter" and people["Priya Nair"]["verify"] == "valid"
    assert people["Ankit Shah"]["provider"] == "Prospeo"
    assert webapp.present.company_rows(db.companies([vid], "qualified"))[0]["revenue"] == "5M"
    pipeline.verify_phase(job, options.clean(keys))
    rows = {r["name"]: r for r in webapp.present.decision_rows(db.people([vid], "ABC"))}
    assert rows["Amit Shah"]["email"] == ""  # failed verification: never offered
    assert not any("key" in str(c[1]) for c in calls)


def test_provider_limit_and_rejected_key(monkeypatch):
    calls = []
    monkeypatch.setattr(providers.requests, "request", lambda *a, **k: calls.append(1) or Reply({}, 401))
    p = providers.Providers({"prospeo_key": "bad"}, lambda m: None)
    assert p.find_email("A B", "x.com") is None and p.find_email("C D", "x.com") is None
    assert len(calls) == 1
    p = providers.Providers({"brave_key": "k", "provider_cap": 0})
    assert p.company("x.com") == {}


def test_keys_are_redacted_in_log():
    errors.record("t", RuntimeError("GET https://x/api?api_key=SECRET123&email=a@b.com"))
    assert "SECRET123" not in open(errors.LOG_PATH, encoding="utf-8").read()


def test_exports_are_safe(monkeypatch):
    vid, _ = crawl_one(monkeypatch, {"enrich": False})
    rows = [dict(name='=HYPERLINK("http://evil","x")\x0b', domain="a.com", company="c")]
    book = load_workbook(export.to_xlsx([], rows, [], leads=rows))
    assert book["All leads"]["B2"].data_type == "s"
    assert "'=HYPERLINK" in export.to_csv(rows).getvalue().decode("utf-8-sig")
    client = webapp.app.test_client()
    for url in (f"/export.xlsx?v={vid}&tier=ABC", f"/export.csv?v={vid}"):
        assert client.get(url).status_code == 200


def test_other_websites_cannot_use_the_app():
    c = webapp.app.test_client()
    assert c.get("/api/projects").status_code == 200
    assert c.get("/api/projects", headers={"Host": "evil.example"}).status_code == 403
    assert c.post("/api/stop", json={}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert c.post("/api/clear", data='{"v":1}', content_type="text/plain").status_code == 415
    assert c.post("/api/stop", json={}).status_code == 200


def test_do_not_contact(monkeypatch):
    vid, _ = crawl_one(monkeypatch, {"enrich": False})
    webapp.app.test_client().post("/api/suppression", json={"values": ["amit.shah@acmesoft.in"]})
    assert [p["name"] for p in db.people([vid], "ABC")] == ["Ankit Shah"]
    db.set_suppressed(["https://www.acmesoft.in/"])
    assert db.people([vid], "ABC") == [] and db.companies([vid], "qualified") == []


def test_private_network_is_never_fetched(monkeypatch):
    monkeypatch.delenv("LEADSCOUT_ALLOW_PRIVATE", raising=False)
    for url in ("http://127.0.0.1/", "http://192.168.1.1/", "http://[::1]/", "file:///etc/passwd"):
        assert not crawl.public_url(url)


def test_dork_finds_wait_for_review():
    client = webapp.app.test_client()
    q = client.post("/api/dork/build", json={"industry": "software company", "location": "Pune", "roles": "CEO, CTO",
                                             "kinds": ["people", "emails"]}).get_json()["queries"]
    assert any(x["query"].startswith("site:linkedin.com/in") for x in q) and q[0]["google_url"].startswith("https://www.google.com/search?q=")
    pasted = ("Asha Rao - CTO - Acme Soft | LinkedIn\nhttps://in.linkedin.com/in/asha-rao\n"
              "Write to hello@acmesoft.in or call +91 20 6712 3456\ncareers@acmesoft.in")
    assert client.post("/api/dork/paste", json={"text": pasted}).get_json()["added"] >= 2
    rows = client.get("/api/dork/leads?status=pending").get_json()["leads"]
    person = next(r for r in rows if r["name"] == "Asha Rao")
    assert person["role"] == "CTO" and person["company"] == "Acme Soft"
    assert not any(r["email"].startswith("careers") for r in rows)
    assert client.get("/export-dork.csv").status_code == 400  # nothing approved yet
    client.post(f"/api/dork/leads/{person['id']}", json={"status": "approved", "email_check": "Verified"})
    out = client.get("/export-dork.csv").data.decode("utf-8-sig")
    assert "Asha Rao" in out and "hello@acmesoft.in" not in out and "Verified" not in out


def test_dork_run_reads_search_results(monkeypatch):
    monkeypatch.setattr(dork.time, "sleep", lambda s: None)
    monkeypatch.setattr(search, "run_query_full", lambda *a, **k: [
        {"url": "https://www.linkedin.com/in/ravi-k", "title": "Ravi Kumar - Founder at Zed Labs | LinkedIn", "body": ""}])
    run = dork.Run()
    run.work(dork.build("software company", "Pune", ["Founder"], ["people"]), options.clean({}), "IN")
    assert [r["company"] for r in dork.rows("pending")] == ["Zed Labs"] and run.added == 1


def test_creator_credit_and_feedback():
    client = webapp.app.test_client()
    page = client.get("/").data.decode()
    assert page.count("https://codingsuru.github.io/") >= 3 and "version" not in page.split("<script>")[0].lower()
    assert client.get("/static/logo.svg").status_code == 200


def test_linkedin_titles_put_employer_in_company():
    url = "https://www.linkedin.com/in/x"
    a = dork.linkedin_person("Rohan Kore - Postree | LinkedIn", url)
    b = dork.linkedin_person("Fahim Kamboo - Founder & CEO, StrataLens | LinkedIn", url)
    assert (a["role"], a["company"]) == ("", "Postree")
    assert (b["role"], b["company"]) == ("Founder & CEO", "StrataLens")


def test_api_search_uses_only_the_users_services(monkeypatch):
    calls = []
    monkeypatch.setattr(providers.requests, "request", fake_api(calls))
    monkeypatch.setattr(details, "mail_provider", lambda d: "")

    def forbidden(*a, **k):
        raise AssertionError("API search must not crawl or use free search engines")
    monkeypatch.setattr(crawl, "analyze", forbidden)
    monkeypatch.setattr(search, "run_query_full", forbidden)
    monkeypatch.setattr(webapp.threading, "Thread", lambda target, args, daemon: type(
        "Now", (), {"start": lambda self: target(*args)})())
    client = webapp.app.test_client()
    assert client.post("/api/api-search", json={"domains": "acme.com", "opts": {}}).status_code == 400
    r = client.post("/api/api-search", json={"domains": "https://www.acmesoft.in/about", "new_name": "Keys",
                                             "opts": {"hunter_key": "h", "zerobounce_key": "z"}})
    assert r.status_code == 200, r.get_json()
    vid = r.get_json()["version_id"]
    leads = client.get(f"/api/lead_list?v={vid}&source=api").get_json()["leads"]
    assert leads and all(x["source"] == "api" and x["found_at"] for x in leads)
    assert client.get(f"/api/lead_list?v={vid}&source=auto").get_json()["leads"] == []
    assert client.get(f"/api/companies?v={vid}&status=qualified&source=api").get_json()["companies"][0]["found_at"]
    assert all(url.startswith(("https://api.hunter.io", "https://api.zerobounce.net")) for _, url, _ in calls)


def test_failed_auto_search_switches_to_dork_and_says_why(monkeypatch):
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: None)
    monkeypatch.setattr(dork.time, "sleep", lambda s: None)

    def auto_fails(profile, opts, job):
        job.failed = "the search engines are refusing or returning nothing (4 queries in a row)"
    monkeypatch.setattr(pipeline, "_run", auto_fails)
    monkeypatch.setattr(search, "run_query_full", lambda *a, **k: [
        {"url": "https://www.linkedin.com/in/ravi-k", "title": "Ravi Kumar - Founder at Zed Labs | LinkedIn", "body": ""}])
    monkeypatch.setattr(webapp.threading, "Thread", lambda target, args, daemon: type(
        "Now", (), {"start": lambda self: target(*args)})())
    webapp.state["profile"] = PROFILE
    client = webapp.app.test_client()
    assert client.post("/api/start", json={"mode": "new_project", "new_name": "Fallback"}).status_code == 200
    s = client.get("/api/status").get_json()
    assert not s["running"] and "refusing" in s["notice"]["reason"] and s["notice"]["found"] == 1 and s["review"] == 1
    pid = db.projects()[0]["id"]
    vid = db.projects()[0]["versions"][0]["id"]
    find = client.get(f"/api/dork/leads?project={pid}").get_json()["leads"][0]
    assert client.get(f"/api/lead_list?v={vid}").get_json()["leads"] == []  # not a lead until approved
    client.post(f"/api/dork/leads/{find['id']}", json={"status": "approved"})
    approved = client.get(f"/api/lead_list?v={vid}&source=dork&period=today").get_json()["leads"]
    assert [x["name"] for x in approved] == ["Ravi Kumar"]
    assert client.get(f"/api/lead_list?v={vid}&period=custom&to=2000-01-01").get_json()["leads"] == []
    assert "Ravi Kumar" in client.get(f"/export.csv?v={vid}&source=dork").data.decode("utf-8-sig")
    assert client.get(f"/export.xlsx?v={vid}").status_code == 200
    for tab in ("guessed", "leads"):
        assert client.get(f"/api/{tab}?v={vid}&source=dork").status_code == 200


def test_blocked_search_engines_are_detected(monkeypatch):
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: None)
    monkeypatch.setattr(search, "run_query", lambda *a, **k: [])
    monkeypatch.setattr(search, "run_query_full", lambda *a, **k: [])
    profile = dict(PROFILE, seeds=[], industries=[f"industry {i}" for i in range(9)],
                   discovery_queries=[f"software company {i}" for i in range(9)])
    pid = db.create_project("Blocked")
    vid = db.create_version(pid, profile)
    job = pipeline.Job()
    job.begin(vid, db.visible(vid))
    seen = []
    pipeline.run(profile, options.clean({"mine_directories": False}), job, vid, db.visible(vid),
                 after=lambda j: seen.append((pipeline.fallback_reason(j), j.running)))
    assert seen and "refusing" in seen[0][0] and seen[0][1] is True and job.running is False


def test_buying_signals_are_strict_and_carry_proof():
    today = __import__("datetime").date(2026, 6, 1)
    careers = "We are hiring!\nSenior Python Developer\nQA Engineer\nApply now"
    found = signals.scan(careers, "https://acme.com/careers", today)
    assert found[0]["type"] == "Hiring" and "Senior Python Developer" in found[0]["text"] and found[0]["url"].endswith("/careers")
    news = "12 May 2026\nWe have opened our new office in Berlin.\nWe are excited, we launched Acme Flow today."
    assert {s["type"] for s in signals.scan(news, "https://acme.com/news", today)} == {"Expansion", "Launch"}
    quiet = ["We help clients raise funding and open new offices.", "In 2019 we launched our first product line.",
             "We are hiring is not something we say: no current openings.", "1 January 2020\nWe have raised a seed funding round."]
    for text in quiet:
        assert signals.scan(text, "https://acme.com/blog", today) == [], text


def test_status_follow_up_and_why_card(monkeypatch):
    monkeypatch.setattr(signals, "detect", lambda pages, domain, block=(): [
        {"type": "Hiring", "text": "Open roles: QA Engineer", "url": f"https://{domain}/careers", "date": "", "seen": "2026-01-01"}])
    vid, _ = crawl_one(monkeypatch, {"enrich": False})
    client = webapp.app.test_client()
    leads = client.get(f"/api/lead_list?v={vid}&signals=1").get_json()["leads"]
    assert leads and leads[0]["lead_status"] == "new" and leads[0]["signals"][0]["type"] == "Hiring"
    pid, first = db.project_of_version(vid), leads[0]
    bad = client.post("/api/track", json={"project_id": pid, "key": first["lead_key"], "status": "maybe"})
    assert bad.status_code == 400
    ok = client.post("/api/track", json={"project_id": pid, "key": first["lead_key"], "status": "contacted",
                                         "note": "Sent intro", "follow_up": "2000-01-01"})
    assert ok.status_code == 200
    assert [x["name"] for x in client.get(f"/api/follow-ups?v={vid}").get_json()["leads"]] == [first["name"]]
    assert [x["name"] for x in client.get(f"/api/lead_list?v={vid}&status_is=contacted").get_json()["leads"]] == [first["name"]]
    card = client.get("/api/card", query_string={"v": vid, "domain": first["domain"], "name": first["name"]}).get_json()
    assert card["person"]["note"] == "Sent intro" and card["signals"] and card["person"]["value"] and card["fit"]
    assert "Sent intro" in client.get(f"/export.csv?v={vid}").data.decode("utf-8-sig")
    assert load_workbook(io.BytesIO(client.get(f"/export.xlsx?v={vid}").data))["Companies"]
    client.post("/api/track", json={"project_id": pid, "key": first["lead_key"], "status": "won"})
    assert client.get(f"/api/follow-ups?v={vid}").get_json()["leads"] == []
    client.delete(f"/api/projects/{pid}")
    assert tracking.get(pid) == {}


def test_prompt_asks_for_details_and_ai_dorks_are_used():
    client = webapp.app.test_client()
    text = client.get("/api/prompt").get_json()["prompt"]
    assert "ASK ME FIRST" in text and "Which leads do you need" in text and "lead_dorks" in text and "{{" not in text
    for n in (1, 2, 3):
        assert client.get(f"/static/guide/step{n}.svg").status_code == 200
    answer = {"target_roles": ["CTO"], "target_companies": {"industries": ["software company"], "cities": ["Pune"]},
              "lead_dorks": [{"find": "people", "query": 'site:linkedin.com/in "CTO" "software company" "Pune"'},
                             {"find": "nonsense", "query": '"software company" "Pune" "contact us"'},
                             {"find": "emails", "query": "{industry} {city} email"}]}
    p = prof.parse("Here you go:\n```json\n" + json.dumps(answer) + "\n```")
    q = dork.profile_queries(prof.normalize(p))
    assert [x["kind"] for x in q] == ["people", "contact"] and q[0]["query"].startswith("site:linkedin.com/in")
    assert prof.summary(p)["lead_dorks"] == 2
    old = prof.normalize(dict(p, lead_dorks=[]))
    assert dork.profile_queries(old)  # profiles without AI searches still get built ones


def test_contact_sends_and_keeps_a_copy_when_it_cannot(monkeypatch):
    sent = []
    monkeypatch.setattr(report.requests, "post", lambda url, **kw: sent.append((url, kw)) or Reply({"success": "true"}))
    client = webapp.app.test_client()
    assert client.post("/api/contact", json={"name": "A", "email": "no", "message": "hi"}).status_code == 400
    good = {"name": "Asha", "email": "asha@example.com", "message": "hello"}
    assert client.post("/api/contact", json=good).status_code == 200
    assert sent[0][0].endswith("/ajax/suruswork395@gmail.com") and sent[0][1]["json"]["message"] == "hello"
    monkeypatch.setattr(report.requests, "post", lambda url, **kw: Reply({"success": "false", "message": "Activate first"}))
    r = client.post("/api/contact", json=good)
    assert r.status_code == 502 and "Activate first" in r.get_json()["error"]
    assert "asha@example.com" in open(os.environ["LEADSCOUT_FEEDBACK"], encoding="utf-8").read()


def test_error_reports_carry_no_lead_data(monkeypatch):
    sent = []
    monkeypatch.setattr(report, "send", lambda subject, fields: sent.append(fields))
    monkeypatch.setattr(report.threading, "Thread", lambda target, args, daemon: type(
        "Now", (), {"start": lambda self: target(*args)})())
    monkeypatch.setenv("LEADSCOUT_REPORT", "1")
    report._sent.clear()
    secret = "no 'Priya Nair' priya@acmesoft.in at https://acmesoft.in/x?api_key=abc +91 98765 43210 C:\\Users\\bob\\leads.db"
    for _ in range(3):
        errors.record("company details of acmesoft.in", ValueError(secret))
    assert len(sent) == 1 and sent[0]["error"] == "ValueError"
    for leak in ("Priya", "acmesoft", "abc", "98765", "bob"):
        assert leak not in json.dumps(sent[0]), leak
    for i in range(20):
        errors.record(f"step {chr(97 + i)}", KeyError("k"))
    assert len(sent) == report.MAX_REPORTS
    client = webapp.app.test_client()
    client.post("/api/reporting", json={"on": False})
    report._sent.clear()
    errors.record("again", ValueError("x"))
    assert len(sent) == report.MAX_REPORTS
    client.post("/api/reporting", json={"on": True})
