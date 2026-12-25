# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Company facts a B2B team needs, read from the pages LeadScout already downloaded: address and location,
phones with their type, emails by department, social profiles, registration numbers, size, founding year,
technology and mail provider. Everything is taken from what the company itself publishes; nothing is guessed."""
import re
from urllib.parse import urlparse

import phonenumbers
from phonenumbers import geocoder

from . import emails as em

SOCIAL = {"linkedin": r"linkedin\.com/(company|school)/", "facebook": r"facebook\.com/", "instagram": r"instagram\.com/",
          "x": r"(twitter|x)\.com/", "youtube": r"youtube\.com/(c/|channel/|user/|@)", "github": r"github\.com/",
          "whatsapp": r"(wa\.me/|api\.whatsapp\.com/send)"}
NOT_A_PROFILE = re.compile(r"/(share|sharer|intent|plugins|hashtag|watch)([/?.]|$)", re.I)
GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
CIN = re.compile(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
VAT = re.compile(r"\bVAT\s*(?:No\.?|Number|ID|Reg(?:istration)?\.?(?:\s*No\.?)?)\s*[:#]?\s*((?:[A-Z]{2})?[\d ]{8,13}\d)", re.I)
FOUNDED = re.compile(r"\b(?:founded|established|incorporated|since|est\.)\s*(?:in\s*)?((?:19|20)\d{2})\b", re.I)
EMPLOYEES = re.compile(r"(\d[\d,]{1,6})\s*\+?\s*(?:full[- ]time\s+)?(?:employees|team members|professionals|engineers|experts|consultants|developers)", re.I)
IN_PIN = re.compile(r"\b[1-9]\d{2}\s?\d{3}\b")
UK_POST = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b")
US_ZIP = re.compile(r"\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b")
ADDR_WORD = re.compile(r"\b(road|street|st\.|floor|tower|park|sector|phase|nagar|building|block|suite|avenue|lane|marg|plot)\b", re.I)
IN_STATES = ("Andhra Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh", "Delhi", "Goa", "Gujarat", "Haryana",
             "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Odisha", "Punjab",
             "Rajasthan", "Tamil Nadu", "Telangana", "Uttar Pradesh", "Uttarakhand", "West Bengal")
TECH = {"WordPress": "wp-content/", "Shopify": "cdn.shopify.com", "Wix": "static.wixstatic.com", "Webflow": "data-wf-page",
        "HubSpot": "js.hs-scripts.com", "Salesforce": "force.com", "Zoho": "salesiq.zoho", "Intercom": "widget.intercom.io",
        "Freshworks": "freshchat", "Google Analytics": "googletagmanager.com", "Hotjar": "static.hotjar.com",
        "Next.js": "/_next/static", "Drupal": "drupal-settings-json"}
MAIL_PROVIDERS = {"google.com": "Google Workspace", "googlemail.com": "Google Workspace", "outlook.com": "Microsoft 365",
                  "zoho": "Zoho Mail", "pphosted.com": "Proofpoint", "mimecast": "Mimecast", "secureserver.net": "GoDaddy",
                  "amazonaws.com": "Amazon SES", "yandex": "Yandex", "protonmail": "Proton", "titan.email": "Titan",
                  "hostinger": "Hostinger"}
DEPARTMENT = [("Sales", r"sales|bd|business|partner|enquir|inquir"), ("Support", r"support|help|care|service"),
              ("HR / careers", r"hr|career|jobs|recruit|talent|hiring"), ("Finance", r"account|billing|finance|invoice"),
              ("Marketing / press", r"marketing|press|media|pr$"), ("Leadership", r"founder|ceo|cto|coo|director|president|owner|md$"),
              ("General", r"info|contact|hello|hi$|admin|office|mail|team|general")]
TLD_REGION = {"in": "IN", "uk": "GB", "de": "DE", "au": "AU", "ca": "CA", "sg": "SG", "ae": "AE", "ie": "IE",
              "nl": "NL", "se": "SE", "dk": "DK", "fi": "FI", "us": "US", "fr": "FR", "nz": "NZ"}


def region_for(domain, default):
    """Which country's dialling rules to use for this company's phone numbers."""
    return TLD_REGION.get(domain.rsplit(".", 1)[-1], default)


def department(local):
    for label, rx in DEPARTMENT:
        if re.match(rx, local):
            return label
    return "Other"


def phone_info(number, region="IN"):
    """{'number','type','location'} for a valid number, else None."""
    try:
        n = phonenumbers.parse(number, region)
    except Exception:
        return None
    if not phonenumbers.is_valid_number(n):
        return None
    T = phonenumbers.PhoneNumberType
    kind = {T.MOBILE: "Mobile", T.FIXED_LINE: "Landline", T.FIXED_LINE_OR_MOBILE: "Landline or mobile",
            T.TOLL_FREE: "Toll-free", T.VOIP: "VoIP"}.get(phonenumbers.number_type(n), "Other")
    return {"number": phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.INTERNATIONAL), "type": kind,
            "location": geocoder.description_for_number(n, "en")}


def mail_provider(domain):
    hosts = " ".join(em.mx_hosts(domain)).lower()
    if not hosts:
        return ""
    return next((name for key, name in MAIL_PROVIDERS.items() if key in hosts), "Own / other")


def _nodes(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _nodes(v)
    elif isinstance(o, list):
        for v in o:
            yield from _nodes(v)


def _text(v):
    if isinstance(v, dict):
        v = v.get("name") or ""
    return " ".join(str(v or "").split())


def _is_org(node):
    t = node.get("@type")
    return any(re.search(r"Organization|Corporation|Business|ProfessionalService", str(x)) for x in (t if isinstance(t, list) else [t]))


def _address_from_schema(node):
    a = node if node.get("@type") == "PostalAddress" else None
    if not a:
        return None
    out = {"street": _text(a.get("streetAddress")), "city": _text(a.get("addressLocality")),
           "state": _text(a.get("addressRegion")), "postal_code": _text(a.get("postalCode")),
           "country": _text(a.get("addressCountry"))}
    if not (out["street"] or out["city"] or out["postal_code"]):
        return None
    out["full"] = ", ".join(x for x in out.values() if x)
    return out


def _address_from_text(text, cities):
    """One postal address written in running text: needs a postcode plus a street-like word or a known city."""
    lines = [" ".join(x.split()) for x in text.split("\n") if x.strip()]
    for i, line in enumerate(lines):
        post = IN_PIN.search(line) or UK_POST.search(line) or US_ZIP.search(line)
        if not post or len(line) > 220:
            continue
        block = line
        for prev in reversed(lines[max(0, i - 3):i]):  # addresses are often split over a few lines
            if len(block) > 160 or not (ADDR_WORD.search(prev) or "," in prev):
                break
            block = prev.rstrip(",") + ", " + block
        city = next((c for c in cities if re.search(rf"\b{re.escape(c)}\b", block, re.I)), "")
        block = re.sub(r"[\s,|]*(?:(?:phone|tel|call|mobile|email)\b|\+\d[\d\s().-]{7,}).*$", "", block, flags=re.I) or block
        if not (city or ADDR_WORD.search(block)):
            continue
        state = next((s for s in IN_STATES if s.lower() in block.lower()), "")
        return {"street": "", "city": city, "state": state, "postal_code": post.group(0), "country": "", "full": block}
    return None


def extract(pages, domain, profile, region):
    """pages: results of crawl.analyze for one company."""
    d = {"description": "", "legal_name": "", "addresses": [], "social": {}, "registration": {}, "founded": "",
         "employees": "", "technology": [], "careers_page": "", "contact_page": ""}
    seen_addr = set()

    def add_addr(a):
        key = re.sub(r"\W", "", a["full"].lower())[:60]
        if key and key not in seen_addr and len(d["addresses"]) < 6:
            seen_addr.add(key)
            d["addresses"].append(a)

    for pg in pages:
        soup, path = pg["soup"], urlparse(pg["url"]).path.lower()
        if not d["contact_page"] and "contact" in path:
            d["contact_page"] = pg["url"]
        if not d["description"]:
            m = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", property="og:description")
            if m and m.get("content"):
                d["description"] = " ".join(m["content"].split())[:400]
        for node in _nodes(pg["ld"]):
            a = _address_from_schema(node)
            if a:
                add_addr(a)
            if _is_org(node):
                d["legal_name"] = d["legal_name"] or _text(node.get("legalName"))
                year = re.match(r"(19|20)\d{2}", _text(node.get("foundingDate")))
                if year:
                    d["founded"] = d["founded"] or year.group(0)
                n = node.get("numberOfEmployees")
                if isinstance(n, dict):
                    n = n.get("value") or n.get("maxValue")
                if n:
                    d["employees"] = d["employees"] or str(n)
        text = soup.get_text("\n")
        for tag in soup.find_all("address"):
            a = _address_from_text(tag.get_text("\n"), profile["cities"])
            if a:
                add_addr(a)
        if "contact" in path or "about" in path or path in ("", "/"):
            a = _address_from_text(text, profile["cities"])
            if a:
                add_addr(a)
        for label, rx in (("GSTIN", GSTIN), ("CIN", CIN), ("VAT", VAT)):
            m = rx.search(text)
            if m and label not in d["registration"]:
                d["registration"][label] = (m.group(1) if m.lastindex else m.group(0)).strip()
        if not d["founded"]:
            m = FOUNDED.search(text)
            if m:
                d["founded"] = m.group(1)
        if not d["employees"]:
            nums = [int(x.replace(",", "")) for x in EMPLOYEES.findall(text[:20000])]
            nums = [x for x in nums if 3 <= x <= 500000]
            if nums:
                d["employees"] = f"{max(nums)}+ (stated on site)"
        for link in pg["all_links"]:
            for name, rx in SOCIAL.items():
                if name not in d["social"] and re.search(r"(//|\.)" + rx, link, re.I) and not NOT_A_PROFILE.search(link):
                    d["social"][name] = link
            if not d["careers_page"] and re.search(r"/(careers?|jobs)(/|$)", urlparse(link).path, re.I):
                if urlparse(link).netloc.endswith(domain):
                    d["careers_page"] = link
        raw = pg.get("html", "")
        for name, needle in TECH.items():
            if name not in d["technology"] and needle in raw:
                d["technology"].append(name)
    d["mail_provider"] = mail_provider(domain)
    return d


def merge(details, extra):
    """Fill gaps from a paid provider or Google Places. What the company itself publishes always wins."""
    for k, v in (extra or {}).items():
        if not v:
            continue
        if k == "addresses":
            details[k] = details.get(k) or v
        elif k in ("social", "registration"):
            details[k] = dict(v, **details.get(k, {}))
        elif k == "technology":
            details[k] = list(dict.fromkeys(details.get(k, []) + v))
        else:
            details[k] = details.get(k) or v
    return details
