# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Buying signals: reasons to contact a company NOW, read from its own careers and news pages.
Deliberately strict (the company must be talking about itself) and every signal carries its proof link."""
import datetime
import re
from urllib.parse import urlparse

from . import crawl

CAREERS = re.compile(r"/(careers?|jobs?|openings|join-us|work-with-us|we-are-hiring)(/|$|\.)", re.I)
NEWS = re.compile(r"/(news|newsroom|press|press-releases?|blog|announcements?)(/|$|\.)", re.I)
US = r"\b(?:we|we've|we're|we’ve|we’re|we have|we are|our (?:company|team) (?:has|is))\b"
PATTERNS = [
    ("Funding", re.compile(US + r".{0,60}\b(?:raised|secured|closed)\b.{0,60}(?:funding|round|series [a-e]\b|seed|investment|million|crore|\$|₹)", re.I)),
    ("Expansion", re.compile(US + r".{0,40}\b(?:open(?:ed|ing)|expand(?:ed|ing))\b.{0,80}\b(?:office|centre|center|facility|branch|market|operations|to|into)\b"
                             r"|\b(?:announc\w+|inaugurat\w+).{0,30}\bour new (?:office|centre|center|facility|branch)\b", re.I)),
    ("Launch", re.compile(US + r".{0,40}\b(?:launch(?:ed|ing)?|introduc(?:ed|ing)|unveil(?:ed|ing))\b"
                          r"|\b(?:announcing|proud to announce|excited to announce).{0,40}\b(?:launch|new)\b", re.I)),
    ("Changing tools", re.compile(US + r".{0,30}\b(?:migrat(?:ed|ing)|mov(?:ed|ing)|switch(?:ed|ing))\b.{0,20}\bto\b", re.I)),
]
HIRING = re.compile(r"we(?:'|’| a)re hiring|we are hiring|now hiring|current (?:job )?openings|open (?:positions|roles)|job openings", re.I)
HIRING_CLEAR = re.compile(r"we(?:'|’| a)re (?:now )?hiring|we are (?:now )?hiring|now hiring", re.I)  # safe on any page
NOT_HIRING = re.compile(r"\bno (?:current |open )?(?:openings|positions|vacancies|roles)\b|not (?:currently )?hiring", re.I)
JOB_TITLE = re.compile(r"^[\w ./&()+\-]{0,50}\b(engineer|developer|designer|manager|analyst|executive|consultant|architect|specialist|"
                       r"lead|recruiter|intern|tester|administrator|scientist)\b[\w ./&()+\-]{0,30}$", re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
MAX_AGE_DAYS = 540


def _dates(text):
    """Every calendar date written in the text."""
    found = []
    for y, m, d in re.findall(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text):
        found.append((y, int(m), d))
    for d, m, y in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)? +([A-Za-z]{3,9}),? +(20\d\d)\b", text):
        found.append((y, _month(m), d))
    for m, d, y in re.findall(r"\b([A-Za-z]{3,9})\.? +(\d{1,2})(?:st|nd|rd|th)?,? +(20\d\d)\b", text):
        found.append((y, _month(m), d))
    out = []
    for y, m, d in found:
        try:
            out.append(datetime.date(int(y), m, int(d)))
        except ValueError:
            pass
    return out


def _month(word):
    w = word[:3].lower()
    return MONTHS.index(w) + 1 if w in MONTHS else 0


def scan(text, url, today=None):
    """Signals found in one page's visible text."""
    today = today or datetime.date.today()
    lines = [" ".join(x.split()) for x in text.split("\n")]
    lines = [x for x in lines if x]
    path = urlparse(url).path
    out = []

    def add(kind, proof, nearby):
        dates = [d for d in _dates(nearby) if d <= today]
        when = max(dates) if dates else None
        if when and (today - when).days > MAX_AGE_DAYS:
            return
        out.append({"type": kind, "text": proof[:200], "url": url, "date": when.isoformat() if when else "",
                    "seen": today.isoformat()})

    if not NOT_HIRING.search(text):
        titles = list(dict.fromkeys(x for x in lines if JOB_TITLE.match(x) and len(x.split()) <= 8
                                   and x[0].isupper() and not x.endswith(".")))
        on_careers = bool(CAREERS.search(path))
        wording = HIRING if on_careers else HIRING_CLEAR  # "Open positions" in a menu or footer proves nothing
        said = next((x for x in lines if wording.search(x) and len(x) <= 220), "")
        if said or (on_careers and len(titles) >= 2 and re.search(r"\bapply\b", text, re.I)):
            roles = ", ".join(titles[:3])
            add("Hiring", f"Open roles: {roles}" if roles and on_careers else said, "")

    for i, line in enumerate(lines):
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if not 20 <= len(sentence) <= 260:
                continue
            old_year = any(int(y) < today.year - 1 for y in re.findall(r"\b(20\d\d)\b", sentence))
            for kind, rx in PATTERNS:
                if not old_year and rx.search(sentence):
                    add(kind, sentence, " ".join(lines[max(0, i - 2):i + 3]))
                    break
    return out


def detect(pages, domain, block=(), analyze=None):
    """Scan the pages already read, plus up to one careers page and two news pages of the same company."""
    analyze = analyze or crawl.analyze
    if not pages:
        return []
    have = {p["url"].rstrip("/") for p in pages}
    own = [u for p in pages for u in p.get("all_links", [])
           if crawl.reg_domain(crawl.domain_of(u)) == domain and u.rstrip("/") not in have]
    careers = sorted((u for u in own if CAREERS.search(urlparse(u).path)), key=len)[:1]
    news = sorted(set(u for u in own if NEWS.search(urlparse(u).path)), key=len)[:2]
    extra = []
    for u in careers + news:
        html = crawl.fetch(u, block)
        if html:
            try:
                extra.append(analyze(html, u))
            except Exception:
                pass
    best = {}
    for p in pages + extra:
        for s in scan(p["soup"].get_text("\n"), p["url"]):
            old = best.get(s["type"])
            if not old or (s["date"], bool(CAREERS.search(urlparse(s["url"]).path))) > (old["date"], bool(CAREERS.search(urlparse(old["url"]).path))):
                best[s["type"]] = s
    order = ["Funding", "Hiring", "Expansion", "Launch", "Changing tools"]
    return [best[k] for k in order if k in best]


def check_company(domain, block=()):
    """On demand, for one company (API, dork or older leads): read its homepage and look. None = could not open it."""
    url = f"https://{domain}"
    html = crawl.fetch(url, block)
    if not html:
        return None
    return detect([crawl.analyze(html, url)], domain, block)
