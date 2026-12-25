# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import re

SIZE_RE = re.compile(r"(\d[\d,]{1,6})\s*\+?\s*(?:full[- ]time\s+)?(?:employees|team members|professionals|engineers|experts|consultants|developers)", re.I)
TLD_GEO = {"india": (".in", ".co.in"), "united kingdom": (".uk", ".co.uk"), "germany": (".de",), "canada": (".ca",),
           "australia": (".au", ".com.au"), "united states": (".us",)}


DIRECTORY_RE = re.compile(r"\b(top\s*\d*\s*(?:rated\s*)?(?:it|software|app|web|mobile)?\s*(?:development\s*)?(?:companies|firms|agencies|developers)|list of|directory|ratings?|rankings?|reviews of|compare|marketplace|find (?:the )?best|hire (?:the )?best|listings?|job (?:board|portal))\b")
DIR_DOMAIN = ("firms", "companies", "directory", "ratings", "rankings", "listing", "reviews", "profiles")


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#\- ]", " ", s.lower())).strip()


def _hit(phrase, text, tokens):
    # whole words only: "it services" must not match inside "audit services" or "visit services"
    if re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?:s|es)?(?![a-z0-9])", text):
        return True
    ws = phrase.split()
    return len(ws) >= 2 and all(len(w) >= 4 for w in ws) and all(w in tokens for w in ws)


def headline(soup):
    parts = [soup.title.get_text(" ") if soup.title else ""]
    for m in soup.find_all("meta"):
        if (m.get("name") or m.get("property") or "").lower() in ("description", "og:description", "og:title", "keywords"):
            parts.append(m.get("content") or "")
    meta = _norm(" ".join(parts))
    heads = _norm(" ".join(h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])[:25]))
    body = _norm(soup.get_text(" ", strip=True)[:1500])
    return meta, _norm(meta + " " + heads + " " + body)


def score(soup, domain, p):
    meta, head = headline(soup)
    htoks = set(head.split())
    full = _norm(soup.get_text(" ", strip=True)[:8000])
    core = [c for c in p["core"] if _hit(c, head, htoks)]
    sup = [c for c in p["supporting"] if _hit(c, head, htoks)]
    mtoks = set(meta.split())
    rej_meta = [c for c in p["reject"] if _hit(c, meta, mtoks)]
    rej_body = [c for c in p["reject"] if c not in rej_meta and _hit(c, head, htoks)]
    pts = min(len(core), 3) * 20
    reasons = []
    if core:
        reasons.append("core: " + ", ".join(core[:4]))
    if any(_hit(c, meta, set(meta.split())) for c in core):
        pts += 15
        reasons.append("in title/meta")
    pts += min(len(sup), 3) * 5
    geo = ""
    for place in p["cities"] + p["countries"]:
        if place.lower() in full:
            geo = place
            break
    if not geo:
        for c in p["countries"]:
            if any(domain.endswith(t) for t in TLD_GEO.get(c.lower(), ())):
                geo = c + " (domain)"
                break
    if geo:
        pts += 10
        reasons.append("geo: " + geo)
    size = None
    sizes = [int(x.replace(",", "")) for x in SIZE_RE.findall(soup.get_text(" ", strip=True)[:20000])]
    sizes = [s for s in sizes if 3 <= s <= 500000]
    if sizes:
        size = max(sizes)
        lo, hi = p["size_min"], p["size_max"]
        if (not lo or size >= lo) and (not hi or size <= hi):
            pts += 10
            reasons.append(f"size ~{size}")
        elif hi and size > hi * 3:
            pts -= 25
            reasons.append(f"too large (~{size})")
        elif lo and size < lo / 2:
            pts -= 10
            reasons.append(f"too small (~{size})")
    # reject words in the title/description = wrong industry. Reject words only in body text are
    # usually the client industries a software company serves, so they barely count.
    core_meta = [c for c in core if _hit(c, meta, mtoks)]
    comp = [c for c in p.get("competitors", []) if _hit(c, head, htoks)]
    if comp:  # vendors of the same kind of product are not buyers
        pts -= 60
        reasons.append("competitor / not a customer: " + ", ".join(comp[:3]))
    if rej_meta:
        # a clear software company (2+ core phrases in its own title/description) that lists client
        # industries is NOT a wrong-industry company
        per = 5 if len(core_meta) >= 2 else 30
        pts -= min(len(rej_meta), 2) * per
        reasons.append(("weak reject: " if per == 5 else "REJECT: ") + ", ".join(rej_meta[:3]))
    if rej_body and len(core) < 2:
        pts -= min(len(rej_body), 2) * 8
        reasons.append("weak reject: " + ", ".join(rej_body[:2]))
    from . import emails as _em
    if DIRECTORY_RE.search(meta) or any(w in _em.sld(domain) for w in DIR_DOMAIN):
        pts -= 60
        reasons.append("directory/listing site")
    if not core:
        reasons.append("no core signal")
    return max(0, min(100, pts)), "; ".join(reasons), size, geo


def is_directory(soup, domain):
    """A page/site that LISTS companies (rankings, directories, 'top 50 ...'). Not a customer, but a source of them."""
    from . import emails as _em
    meta, _ = headline(soup)
    return bool(DIRECTORY_RE.search(meta) or any(w in _em.sld(domain) for w in DIR_DOMAIN))


EN_WORDS = set("""the and of to in for with we our is are on at as by from that this your you can it be an or have has more about us
who what how why when where which will all not but their they them its into over than also if so""".split())


def english_status(soup):
    """'english' (homepage is in English), 'has_english_version' (other language but an English version exists) or
    'not_english'. When there is too little text to judge, the company is given the benefit of the doubt."""
    html = soup.find("html")
    lang = ((html.get("lang") if html else "") or "").lower()
    words = re.findall(r"[a-z\u00e0-\u00ff']+", soup.get_text(" ", strip=True)[:3000].lower())
    ratio = (sum(w in EN_WORDS for w in words) / len(words)) if len(words) >= 30 else None
    if ratio is not None and ratio >= 0.12:
        return "english"
    if ratio is None and (lang.startswith("en") or not lang):
        return "english"
    for l in soup.find_all("link", rel=True):
        if "alternate" in (l.get("rel") or []) and (l.get("hreflang") or "").lower().startswith("en"):
            return "has_english_version"
    for a in soup.find_all("a", href=True):
        t, h = a.get_text(" ", strip=True).lower(), a["href"].lower()
        if t in ("en", "eng", "english", "english version", "en-gb", "en-us") or re.search(r"(^|/)en([/_-]|$)", h) or "lang=en" in h:
            return "has_english_version"
    return "english" if (lang.startswith("en") and ratio is not None and ratio >= 0.08) else "not_english"
