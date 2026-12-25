# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Dork search: the second way to find leads.

Builds advanced search queries, reads what the search engines return (and pasted search results), and puts every
find in a review queue. Nothing here counts as a lead until YOU have checked and approved it.
LinkedIn pages are never opened: only the title and snippet the search engine shows are read."""
import re
import threading
import time
from urllib.parse import quote_plus

import phonenumbers

from . import crawl, db, emails as em, errors, providers as prv, search

MAX_QUERIES = 12        # per run: search engines block clients that ask much more than this
MAX_PASTE = 200_000
KINDS = {"people": "Decision makers on LinkedIn (from search results)", "emails": "Published business emails",
         "contact": "Contact and phone pages", "team": "Company team pages", "files": "Brochures and PDFs"}
FIELDS = ("name", "role", "company", "email", "phone", "url")
ROLE_WORD = re.compile(r"founder|owner|chief|\b(ceo|cto|coo|cfo|cio|cmo|vp|md)\b|president|director|head|manager|lead|partner|"
                       r"engineer|developer|consultant|officer|entrepreneur|investor", re.I)
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")


def _quoted(items):
    items = [f'"{x.strip()}"' for x in items if x.strip()]
    return items[0] if len(items) == 1 else "(" + " OR ".join(items) + ")" if items else ""


def _query(kind, q):
    return {"kind": kind, "label": KINDS[kind], "query": q, "google_url": "https://www.google.com/search?q=" + quote_plus(q)}


def build(industry, location, roles, kinds):
    """[{kind, label, query, google_url}]"""
    ind, loc, role = _quoted([industry]), _quoted([location]), _quoted(roles[:4])
    if not ind:
        return []
    templates = {
        "people": [f"site:linkedin.com/in {role} {ind} {loc}"] + [f'site:linkedin.com/in "{r.strip()}" {ind} {loc}' for r in roles[:3]],
        "emails": [f'{ind} {loc} ("@gmail.com" OR "email us" OR "mail us") -site:linkedin.com -site:naukri.com',
                   f'{ind} {loc} {role} "email" -site:linkedin.com'],
        "contact": [f'{ind} {loc} "contact us" ("phone" OR "call us") -site:linkedin.com -site:justdial.com'],
        "team": [f'{ind} {loc} ("our team" OR "leadership team") {role} -site:linkedin.com'],
        "files": [f'filetype:pdf {ind} {loc} ("contact" OR "email") -resume -cv'],
    }
    out, seen = [], set()
    for kind in KINDS:
        if kind not in kinds:
            continue
        for q in templates[kind]:
            q = " ".join(q.split())
            if q not in seen:
                seen.add(q)
                out.append({"kind": kind, "label": KINDS[kind], "query": q,
                            "google_url": "https://www.google.com/search?q=" + quote_plus(q)})
    return out


# ---------------- reading results ----------------
def _phones(text, region):
    out = []
    for m in phonenumbers.PhoneNumberMatcher(text, region, leniency=phonenumbers.Leniency.VALID):
        n = phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
        if n not in out:
            out.append(n)
    return out


def _emails(text):
    found = (em.clean_email(x) for x in em.EMAIL_RE.findall(em.deobfuscate(text)))
    return list(dict.fromkeys(e for e in found if e and em.is_outreach(e.split("@")[0])))


def linkedin_person(title, url):
    """'Asha Rao - CTO - Acme | LinkedIn' -> a candidate. None when the title is not a person's profile."""
    if "linkedin.com/in/" not in url:
        return None
    title = re.sub(r"\s*[|\-–—]\s*LinkedIn.*$", "", title).replace("...", "").strip()
    parts = [p.strip() for p in re.split(r"\s[-–—|]\s", title) if p.strip()]
    if not parts or not 2 <= len(parts[0].split()) <= 4 or any(ch.isdigit() for ch in parts[0]):
        return None
    role, company = (parts[1] if len(parts) > 1 else ""), (parts[2] if len(parts) > 2 else "")
    at = re.match(r"(.+?)\s+(?:at|@)\s+(.+)", role)
    if at:
        role, company = at.group(1), company or at.group(2)
    comma = re.match(r"(.+?),\s*(.+)", role)
    if comma and ROLE_WORD.search(comma.group(1)) and not company:
        role, company = comma.group(1), comma.group(2)
    elif role and not company and not ROLE_WORD.search(role):
        role, company = "", role  # 'Name - Acme Ltd': the second part is the employer, not a job title
    return {"name": parts[0], "role": role, "company": company, "email": "", "phone": "", "url": url.split("?")[0]}


def candidates(result, region="IN", open_page=False):
    """Turn one search result {url,title,body} into review rows."""
    url, title, body = result.get("url") or "", result.get("title") or "", result.get("body") or ""
    person = linkedin_person(title, url)
    if person:
        return [dict(person, snippet=body[:300])]
    if not url or "linkedin.com" in url:
        return []
    text = f"{title} {body}"
    mails, tels = _emails(text), _phones(text, region)
    if open_page and not crawl.blocked(url):
        html = crawl.fetch(url)  # obeys robots.txt and never leaves the public internet
        if html:
            page = crawl.analyze(html, url, region)
            mails = list(dict.fromkeys(mails + [e for e in (em.clean_email(x) for x in sorted(page["emails"]))
                                                if e and em.is_outreach(e.split("@")[0])]))
            tels = list(dict.fromkeys(tels + page["phones"]))
    if not (mails or tels):
        return []
    company = re.split(r"\s[|\-–—:]\s", title)[0][:80] if title else crawl.domain_of(url)
    base = {"name": "", "role": "", "company": company, "url": url, "snippet": body[:300]}
    if not mails:
        return [dict(base, email="", phone=tels[0])]
    return [dict(base, email=e, phone=tels[0] if tels else "") for e in mails[:5]]


def from_pasted(text, region="IN"):
    """Candidates from anything copied off a results page: links, titles, emails, numbers."""
    text = str(text)[:MAX_PASTE]
    out, last_title = [], ""
    for line in (" ".join(x.split()) for x in text.splitlines()):
        if not line:
            continue
        urls = URL_RE.findall(line)
        words = URL_RE.sub("", line).strip()
        if urls and "linkedin.com/in/" in urls[0]:
            slug = urls[0].split("linkedin.com/in/")[1].strip("/").split("?")[0]
            guess = " ".join(w for w in slug.split("-") if w.isalpha()).title()
            p = linkedin_person(words or last_title or guess, urls[0])
            if p:
                out.append(dict(p, snippet=line[:300]))
        else:
            for e in _emails(line):
                out.append(dict(name="", role="", company=e.split("@")[1], email=e, phone="",
                                url=urls[0] if urls else "", snippet=line[:300]))
            if not _emails(line):
                for n in _phones(line, region):
                    out.append(dict(name="", role="", company=last_title[:80], email="", phone=n,
                                    url=urls[0] if urls else "", snippet=line[:300]))
        if words and "linkedin" in words.lower() and not urls:
            last_title = words
        elif words and len(words) < 90:
            last_title = words
    return out


# ---------------- review queue ----------------
def init():
    with db._lock, db._conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS dork_leads(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, role TEXT, company TEXT, email TEXT, phone TEXT, url TEXT,
            snippet TEXT, kind TEXT, status TEXT DEFAULT 'pending', email_check TEXT DEFAULT '',
            created TEXT DEFAULT CURRENT_TIMESTAMP, key TEXT UNIQUE)""")
        if "project_id" not in [r[1] for r in c.execute("PRAGMA table_info(dork_leads)")]:
            c.execute("ALTER TABLE dork_leads ADD COLUMN project_id INTEGER DEFAULT 0")


def _blocked(row, stop):
    email = (row.get("email") or "").lower()
    domain = crawl.reg_domain(crawl.domain_of(row.get("url") or ""))
    return email in stop or (email.split("@")[-1] in stop if email else False) or domain in stop


def add(rows, kind, project_id=0):
    init()
    stop, added = db.suppressed(), 0
    with db._lock, db._conn() as c:
        for r in rows:
            if _blocked(r, stop):
                continue
            key = "|".join((r.get("email") or "", r.get("url") or "", "" if r.get("email") else r.get("phone") or "")).lower()
            added += c.execute("""INSERT OR IGNORE INTO dork_leads(name,role,company,email,phone,url,snippet,kind,key,project_id)
                                  VALUES(?,?,?,?,?,?,?,?,?,?)""",
                               [str(r.get(f) or "")[:500] for f in FIELDS] + [str(r.get("snippet") or "")[:300], kind, f"{project_id}|{key}", project_id]).rowcount
    return added


def rows(status=None, project_id=None):
    init()
    stop = db.suppressed()
    with db._lock, db._conn() as c:
        where, args = [], []
        for column, value in (("status", status), ("project_id", project_id)):
            if value is not None:
                # finds saved before projects were tracked (project_id 0) show in every project
                where.append("project_id IN (?,0)" if column == "project_id" else column + "=?")
                args.append(value)
        q = ("SELECT *, datetime(created,'localtime') AS found_at FROM dork_leads"
             + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC")
        got = [dict(r) for r in c.execute(q, args)]
    return [r for r in got if not _blocked(r, stop)]


def update(lead_id, changes):
    """Approve / reject, and correct any field while reviewing."""
    init()
    allowed = {k: str(changes[k]).strip()[:500] for k in FIELDS if k in changes}
    if changes.get("status") in ("pending", "approved", "rejected"):
        allowed["status"] = changes["status"]
    if "email" in allowed:
        allowed["email_check"] = ""  # an edited address has not been checked
    if "email_check" in changes:
        allowed["email_check"] = str(changes["email_check"])[:200]
    if allowed:
        with db._lock, db._conn() as c:
            c.execute(f"UPDATE dork_leads SET {', '.join(k + '=?' for k in allowed)} WHERE id=?",
                      list(allowed.values()) + [lead_id])


def clear(status, project_id):
    init()
    with db._lock, db._conn() as c:
        c.execute("DELETE FROM dork_leads WHERE status=? AND project_id IN (?,0)", (status, project_id))


def delete_project(project_id):
    init()
    with db._lock, db._conn() as c:
        c.execute("DELETE FROM dork_leads WHERE project_id=?", (project_id,))


def as_leads(project_id):
    """Approved finds in the same shape as other leads, so Results and exports can show them together."""
    out = []
    for r in rows("approved", project_id):
        domain = r["email"].split("@")[-1] if r["email"] else ("" if "linkedin.com" in r["url"] else crawl.domain_of(r["url"]))
        out.append(dict(r, source="dork", domain=domain, group="verified" if r["email"] else "route",
                        group_label="Dork find, approved by you", email_status="Approved by you" if r["email"] else "",
                        direct_phone="", inbox="", inboxes="", confidence=None, tier="", source_url=r["url"],
                        linkedin=r["url"] if "linkedin.com/in/" in r["url"] else "", flags=""))
    return out


def profile_queries(profile):
    """Queries for the automatic switch from auto search: the AI's own lead searches, else ones built from the profile."""
    ready = [_query(d["find"], d["query"]) for d in profile.get("lead_dorks") or []]
    if ready:
        return ready[:MAX_QUERIES]
    industries = profile.get("industries") or profile.get("core") or []
    cities = profile.get("cities") or profile.get("countries") or [""]
    groups = [build(ind, cities[i % len(cities)], profile.get("target_roles") or [], ["people", "emails", "contact"])
              for i, ind in enumerate(industries[:3])]
    mixed = []
    for n in range(max((len(g) for g in groups), default=0)):
        mixed += [g[n] for g in groups if n < len(g)]
    return mixed[:MAX_QUERIES]


# ---------------- background run ----------------
class Run:
    def __init__(self, log=None, should_stop=None, project_id=0):
        self.running, self.stop, self.logs, self.added = False, False, [], 0
        self.extra_log, self.should_stop, self.project_id = log, should_stop, project_id
        self.lock = threading.Lock()

    def log(self, m):
        if self.extra_log:
            self.extra_log("Dork: " + m)
        self.logs = (self.logs + [time.strftime("%H:%M:%S  ") + m])[-100:]

    def work(self, queries, opts, region):
        try:
            keys = prv.Providers(opts, self.log)
            searx = opts.get("searx_url") or None
            engines = (opts.get("discovery_engines") or "duckduckgo").split(",")
            for i, q in enumerate(queries):
                if self.stop or (self.should_stop and self.should_stop()):
                    break
                got = []
                for eng in ([None] if searx else [engines[(i + k) % len(engines)] for k in range(min(2, len(engines)))]):
                    try:
                        got = search.run_query_full(q["query"], 15, searx, region, eng)
                    except Exception as e:
                        self.log(f"search engine {eng or 'SearxNG'} refused ({type(e).__name__})")
                    if got:
                        break
                if keys.has("brave_key"):
                    got = got + keys.brave_results(q["query"], 15)
                found = []
                for r in got:
                    try:
                        found += candidates(r, region, open_page=q["kind"] != "people")
                    except Exception as e:
                        errors.record("reading a search result", e)
                n = add(found, q["kind"], self.project_id)
                self.added += n
                self.log(f"{i + 1}/{len(queries)}: {len(got)} results, {n} new to review")
                time.sleep(2)
            self.log(f"Done. {self.added} new item(s) waiting for your review.")
        except Exception as e:
            errors.record("dork search", e)
            self.log(f"ERROR: {type(e).__name__} (details are in leadscout.log)")
        finally:
            self.running = False
