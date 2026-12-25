# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import json, re
from urllib.parse import urlparse

try:
    from wordfreq import zipf_frequency as _zipf
except Exception:
    _zipf = None
try:
    import gender_guesser.detector as _gd
    try:
        _det = _gd.Detector(case_sensitive=False)
    except TypeError:
        _det = _gd.Detector(case_insensitive=True)
except Exception:
    _det = None

REJECT = set("""please select letter from risk solutions solution semiconductor corp corporation material handling sir
contact team our meet about us read more learn view all board advisory advisor chief officer director manager founder
cofounder co president vice managing senior executive operations operation technology technologies engineering human
resources marketing sales finance business development customer success general partner partners get started join email
phone call office address follow share group management leadership services service systems system software global
international limited ltd inc llc pvt private company companies industries holdings capital asset assets investment
investments privacy policy terms cookie cookies careers career jobs news blog press home login sign register submit send
message new york san francisco los angeles united states kingdom india digital media consulting consultants research
testimonials testimonial clients client customers product products platform labs lab studio studios network networks
university college institute school foundation trust welcome hello thank thanks story vision mission values culture
life work works working head heads lead leads officer officers staff members member people profile profiles bio
director's ceo cto coo cio cfo cmo vp hr it access direct developments handle choice miracle cleaners cleaning dry
logistics express mart store shop hotel hospital clinic bank trading traders enterprises enterprise ventures infotech
infosystems softech webs web mobile app apps cloud data labs agency agencies tech studio design designs creative
reserved rights copyright subscribe download demo free quote request pricing portfolio case study studies spotlight
healthcare startup startups execution strategist strategists titles title automotive hospitality retail turnkey seo ppc
africa america asia europe australia canada dubai london singapore germany france kingdom states arabia emirates
breeze shadow led job jobs fintech edtech proptech insurtech ecommerce commerce bidvest""".split())
COMMON_SURNAMES = set("""singh kumar sharma patel shah khan gupta jain mehta nair iyer reddy rao das ali ahmed hussain malik verma
mishra joshi desai kapoor chopra bose sen roy ghosh dutta saha paul john james george thomas david young king hunt best
rich love will mark grant lee wood stone""".split())
_U, _L = "A-ZÀ-ÖØ-ÞŁŚŻŠŽČĆ", "a-zA-ZÀ-ÖØ-öø-ÿŁłŚśŻżŠšŽžČčĆćĘęĄąŃńŘřĞğŞşİı"
TOKEN = re.compile(rf"^[{_U}][{_L}'’\-]{{1,20}}$|^[{_U}]\.$")
FIND = re.compile(rf"([{_U}][{_L}'’\-]+(?:\s[{_U}]\.?)?(?:\s[{_U}][{_L}'’\-]+){{1,2}})")

SYN = {
    "ceo": ["chief executive officer"], "cto": ["chief technology officer", "chief technical officer"],
    "coo": ["chief operating officer"], "cio": ["chief information officer"],
    "co-founder": ["cofounder", "co founder"],
    "vp engineering": ["vice president engineering", "vice president of engineering", "vp of engineering"],
    "head of people": ["chief people officer"], "hr director": ["director of hr", "head of hr"],
    "managing director": ["md"], "founder": [],
}


def build_role_re(roles):
    allr = set()
    for r in roles:
        allr.add(r.lower())
        allr.update(SYN.get(r.lower(), []))
    allr.update(["chief executive officer", "founder", "co-founder"])
    parts = sorted((re.escape(r) for r in allr if r != "md"), key=len, reverse=True)
    return re.compile(r"(?<![A-Za-z])(" + "|".join(parts) + r")(?![A-Za-z])", re.I)


def valid_name(name, company_tokens=()):
    name = " ".join(name.replace(",", " ").split())
    if name.isupper():
        name = name.title()
    toks = name.split()
    if not 2 <= len(toks) <= 4 or any(not TOKEN.match(t) for t in toks):
        return False
    low = [t.lower().strip(".") for t in toks]
    if any(t in REJECT for t in low):
        return False
    if sum(1 for t in low if t in company_tokens) >= 2:
        return False
    if _zipf and not _first_known(low[0]):
        zf, zl = _zipf(low[0], "en"), _zipf(low[-1], "en")
        # two ordinary English words ("Spotlight Card", "South Africa") = not a person; "Dev Patel" is fine
        if zf >= 3.5 and zl >= 3.5 and low[-1] not in COMMON_SURNAMES:
            return False
        if low[-1] not in COMMON_SURNAMES and zl >= 4.3:
            return False
    return True


def _first_known(first):
    return bool(_det) and _det.get_gender(first.strip(".").title()) != "unknown"


def name_known(name):
    if not _det:
        return False
    return _det.get_gender(name.split()[0].strip(".")) != "unknown"


def _decode_cf(h):
    try:
        b = bytes.fromhex(h)
        return "".join(chr(x ^ b[0]) for x in b[1:])
    except Exception:
        return ""


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _find_name(txt, ctoks):
    for m in FIND.finditer(txt):
        if valid_name(m.group(1), ctoks):
            return m.group(1)
    return None


TEAM_CTX = re.compile(r"(?<![a-z])(team|leader|founder|management|people|member|staff|board|executive|meet|bio|profile)", re.I)
TESTI_CTX = re.compile(r"(?<![a-z])(testimonial|review|client|feedback|quote|slider|carousel|swiper|case-?stud|success-?stor|portfolio|partner|award|press|blog|post|news|logo)", re.I)
TEAMPAGE = re.compile(r"team|leader|management|people|founder|who-we-are|our-story|about|board|executive", re.I)
ORG_AFTER = re.compile(r"\b(?:at|of|@)\s+([A-Z][\w&.\-]+)")


def _ctx(node, page_team):
    s, n = "", node
    for _ in range(7):
        if n is None or not hasattr(n, "get"):
            break
        s += " " + " ".join(n.get("class") or []) + " " + (n.get("id") or "")
        n = n.parent
    if TESTI_CTX.search(s):
        return "testimonial"
    return "team" if (TEAM_CTX.search(s) or page_team) else "other"


def extract_people(soup, ld_blocks, role_re, ctoks, page_url=""):
    """Return people found on one page. ctx: schema / team / other. Testimonials are skipped."""
    out = {}
    page_team = bool(TEAMPAGE.search(urlparse(page_url).path))

    def add(name, role, method, base, ctx, email="", phone="", linkedin=""):
        name = " ".join(name.split())
        if name.isupper():
            name = name.title()
        if not valid_name(name, ctoks):
            return
        k = name.lower()
        if k not in out or base > out[k]["base"]:
            out[k] = dict(name=name, role=role, method=method, base=base, ctx=ctx, card_email=email, card_phone=phone, linkedin=linkedin)

    for data in ld_blocks:
        for node in _walk(data):
            t = node.get("@type")
            if (t == "Person" or (isinstance(t, list) and "Person" in t)) and node.get("name"):
                m = role_re.search(str(node.get("jobTitle") or ""))
                if m:
                    same = node.get("sameAs")
                    li = next((str(u) for u in (same if isinstance(same, list) else [same]) if u and "linkedin.com/in/" in str(u)), "")
                    add(str(node["name"]), m.group(1), "schema", 50, "schema",
                        email=str(node.get("email") or "").replace("mailto:", ""), phone=str(node.get("telephone") or ""),
                        linkedin=li)

    for s in soup.find_all(string=role_re):
        if s.parent is None or s.parent.name in ("script", "style", "noscript", "title"):
            continue
        txt = " ".join(s.split())
        if len(txt) > 80:
            continue
        ctx = _ctx(s.parent, page_team)
        if ctx == "testimonial":
            continue
        m = role_re.search(txt)
        role = m.group(1)
        org = ORG_AFTER.search(txt[m.end():])
        if org and org.group(1).lower().strip(".,") not in ctoks:
            continue  # "CEO at SomeOtherCompany" = a client quote, not our team
        base = 45 if ctx == "team" else 15
        inline = _find_name(txt[:m.start()], ctoks) or _find_name(txt[m.end():], ctoks)
        if inline:
            add(inline, role, "inline", base, ctx)
            continue
        node, done, skip = s.parent, False, False
        for _ in range(3):
            node = node.parent
            if node is None:
                break
            ntext = node.get_text(" ", strip=True)
            if len(ntext) > 400:
                break
            if len(ntext) > 100 and re.search(r'[\u201c\u201d"]', ntext):
                skip = True  # contains a quotation -> testimonial card
                break
            strings = [" ".join(x.split()) for x in node.stripped_strings]
            if txt not in strings:
                continue
            i = strings.index(txt)
            for j in (i - 1, i - 2, i + 1, i + 2):
                if 0 <= j < len(strings):
                    c = strings[j]
                    if len(c) <= 40 and not role_re.search(c) and valid_name(c, ctoks):
                        mail, tel = "", ""
                        a = node.select_one('a[href^="mailto:"]')
                        if a:
                            mail = a["href"][7:].split("?")[0]
                        cf = node.select_one("[data-cfemail]")
                        if cf and not mail:
                            mail = _decode_cf(cf["data-cfemail"])
                        t = node.select_one('a[href^="tel:"]')
                        if t:
                            tel = t["href"][4:]
                        li = node.select('a[href*="linkedin.com/in/"]')
                        # more than one profile link means this box holds several people: do not guess whose is whose
                        add(c, role, "card", base, ctx, email=mail, phone=tel,
                            linkedin=li[0]["href"].split("?")[0] if len(li) == 1 else "")
                        done = True
                        break
            if done:
                break
    return list(out.values())
