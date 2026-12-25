# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import random, re, smtplib, socket, string, unicodedata
import requests
from functools import lru_cache
from urllib.parse import unquote
import dns.resolver

FREE = {"gmail.com", "yahoo.com", "yahoo.in", "outlook.com", "hotmail.com", "live.com", "aol.com",
        "icloud.com", "proton.me", "protonmail.com", "rediffmail.com"}
JUNK_LOCAL = {"noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster",
              "webmaster", "abuse", "privacy", "unsubscribe", "root", "gdpr", "dpo", "legal"}
JUNK_DOMAIN = {"yourcompany.com", "yoursite.com", "mysite.com", "example.com", "domain.com", "email.com", "sentry.io", "wixpress.com", "yourdomain.com",
               "company.com", "test.com", "sentry-next.wixpress.com", "godaddy.com"}
BAD_END = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".woff", ".pdf")
GENERIC = {"info", "contact", "hello", "hi", "sales", "support", "admin", "office", "hr", "careers", "jobs",
           "team", "enquiry", "enquiries", "inquiry", "inquiries", "mail", "help", "marketing", "press",
           "media", "business", "bd", "partners", "partnership", "general", "accounts", "billing", "recruitment"}
SYNTAX = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9\-]+(\.[a-z0-9\-]+)*\.[a-z]{2,}$")
SECOND = {"co", "com", "org", "net", "ac", "gov", "edu", "nic"}


def deobfuscate(text):
    t = re.sub(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", "@", text, flags=re.I)
    return re.sub(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", ".", t, flags=re.I)


PLACEHOLDER_LOCAL = {"firstl", "jdoe", "john.doe", "johndoe", "johnsmith", "john.smith", "yourname", "your.name", "name",
                     "firstname", "firstname.lastname", "first.last", "firstlast", "user", "username", "you", "youremail",
                     "email", "test", "sample", "demo", "someone", "example", "abc", "xyz", "jane.doe", "janedoe",
                     "lastname", "fname", "fname.lname", "flast", "f.last", "john", "jane", "mymail", "yourmail"}
OUTREACH_BAD = re.compile(r"^(hr|hrd|career|careers|jobs?|recruit\w*|talent|hiring|people|applicants?(\.\w+)?|resume|cv|press|media|"
                          r"abuse|legal|compliance|privacy|dpo|gdpr|billing|accounts?|invoices?|payroll|unsubscribe|grievance|"
                          r"complaints?|security|vendors?|procurement)$")


def is_truncated(local):
    """'suppor@' is a cut-off 'support@': never a real mailbox."""
    return len(local) >= 4 and any(g.startswith(local) and g != local for g in GENERIC)


def is_outreach(local):
    """False for HR / careers / billing style inboxes that are useless for sales outreach."""
    return not OUTREACH_BAD.match(local)


def decode_cf(hexstr):
    """Cloudflare 'email protection' encoding: first byte is an XOR key."""
    try:
        b = bytes.fromhex(hexstr)
        return "".join(chr(x ^ b[0]) for x in b[1:])
    except Exception:
        return ""


def clean_email(e):
    e = unquote(e or "").strip().strip(".,;:()<>[]\"'").lower()
    if not SYNTAX.match(e) or e.endswith(BAD_END):
        return None
    local, domain = e.split("@")
    if local in JUNK_LOCAL or domain in JUNK_DOMAIN or local in PLACEHOLDER_LOCAL or is_truncated(local):
        return None
    if re.search(r"(^|\.)(yourdomain|yourcompany|yoursite|mysite|mycompany|domain|example|sitename)\.", domain):
        return None
    return e


def sld(d):
    p = d.lower().split(".")
    if len(p) >= 3 and p[-2] in SECOND:
        return p[-3]
    return p[-2] if len(p) >= 2 else d


def same_family(a, b):
    x, y = sld(a), sld(b)
    return x == y or (min(len(x), len(y)) >= 5 and (x.startswith(y) or y.startswith(x)))


def is_generic(local):
    return local in GENERIC


@lru_cache(maxsize=4096)
def mx_hosts(domain):
    try:
        ans = dns.resolver.resolve(domain, "MX", lifetime=5)
        return [str(r.exchange).rstrip(".") for r in sorted(ans, key=lambda r: r.preference)]
    except Exception:
        return []


def mx_ok(domain):
    return bool(mx_hosts(domain))


# ---- name -> email pattern logic ----
def ascii_fold(s):
    """'José' -> 'jose', 'Straße' -> 'strasse', 'Søren' -> 'soren'."""
    s = s.lower().replace("ß", "ss").replace("ø", "o").replace("æ", "ae").replace("ł", "l").replace("đ", "d")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def split_name(name):
    toks = [re.sub(r"[^a-z]", "", ascii_fold(t)) for t in name.split()]
    toks = [t for t in toks if len(t) > 1]
    return (toks[0], toks[-1]) if len(toks) >= 2 else (None, None)


def build(pattern, f, l):
    return {"first": f, "last": l, "first.last": f"{f}.{l}", "firstlast": f + l, "flast": f[0] + l,
            "f.last": f"{f[0]}.{l}", "firstl": f + l[0], "first_last": f"{f}_{l}",
            "last.first": f"{l}.{f}", "lastf": l + f[0]}[pattern]


PATTERNS = ["first.last", "first", "flast", "firstlast", "f.last", "firstl", "first_last", "last", "last.first", "lastf"]


def match_pattern(local, f, l):
    for p in PATTERNS:
        if build(p, f, l) == local:
            return p
    return None


def fuzzy(local, f, l):
    if len(local) < 4 or is_generic(local):
        return False
    return local.startswith(f[:4]) or local.startswith(l[:4]) or f.startswith(local) or l.startswith(local)


# ---- optional SMTP probe ----
_p25 = None


def port25_open():
    global _p25
    if _p25 is None:
        try:
            socket.create_connection(("gmail-smtp-in.l.google.com", 25), timeout=6).close()
            _p25 = True
        except Exception:
            _p25 = False
    return _p25


def reset_port25():
    global _p25
    _p25 = None


def smtp_probe(email):
    domain = email.split("@")[1]
    hosts = mx_hosts(domain)
    if not hosts:
        return "unknown"
    try:
        s = smtplib.SMTP(timeout=10)
        s.connect(hosts[0], 25)
        s.helo("mail-check.local")
        s.mail("probe@mail-check.local")
        bogus = "".join(random.choices(string.ascii_lowercase, k=14)) + "@" + domain
        c_bogus, _ = s.rcpt(bogus)
        c_real, _ = s.rcpt(email)
        s.quit()
    except Exception:
        return "unknown"
    if c_bogus in (250, 251):
        return "catch-all"
    if c_real in (250, 251):
        return "valid"
    return "invalid" if c_real in (550, 551, 553, 554) else "unknown"


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
ROLE_LOCALS = {"founder", "founders", "ceo", "cto", "coo", "cio", "md", "director", "president", "owner", "chairman"}
ROLE_KEYS = {"founder": ["founder"], "founders": ["founder"], "ceo": ["ceo", "chief executive"],
             "cto": ["cto", "chief technology", "chief technical"], "coo": ["coo", "chief operating"],
             "cio": ["cio", "chief information"], "md": ["managing director"], "director": ["director"],
             "president": ["president"], "owner": ["founder", "owner"], "chairman": ["chairman"]}
INBOX_PRI = ["founder", "founders", "ceo", "info", "hello", "contact", "hi", "sales", "business", "enquiry", "enquiries"]
HUNTER_MAP = {"{first}": "first", "{first}.{last}": "first.last", "{f}{last}": "flast", "{first}{last}": "firstlast",
              "{f}.{last}": "f.last", "{first}{l}": "firstl", "{first}_{last}": "first_last", "{last}": "last",
              "{last}.{first}": "last.first", "{last}{f}": "lastf"}


def rank_inbox(e):
    loc = e.split("@")[0]
    return INBOX_PRI.index(loc) if loc in INBOX_PRI else (90 if loc in ("hr", "careers", "jobs", "recruitment") else 50)


@lru_cache(maxsize=512)
def hunter_pattern(domain, key):
    """Optional: Hunter.io free tier (about 25 searches/month). Returns the company's email pattern or None."""
    try:
        r = requests.get("https://api.hunter.io/v2/domain-search", params={"domain": domain, "api_key": key, "limit": 5}, timeout=15)
        return HUNTER_MAP.get((r.json().get("data") or {}).get("pattern") or "")
    except Exception:
        return None
