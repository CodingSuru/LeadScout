# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import difflib, ipaddress, json, os, re, socket
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import phonenumbers
import requests
from bs4 import BeautifulSoup

from . import emails as em

try:
    import tldextract
    _TLD = tldextract.TLDExtract(suffix_list_urls=())  # bundled Public Suffix List, no download
except Exception:
    _TLD = None

UA = "Mozilla/5.0 (compatible; LeadScoutBot/2.0; +research)"
AGGREGATORS = ("linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com",
               "pinterest.com", "clutch.co", "goodfirms.co", "justdial.com", "indiamart.com", "sulekha.com",
               "ambitionbox.com", "glassdoor.com", "naukri.com", "indeed.com", "monster.com", "medium.com",
               "quora.com", "reddit.com", "wikipedia.org", "github.com", "crunchbase.com", "tracxn.com", "g2.com",
               "capterra.com", "softwareadvice.com", "topdevelopers.co", "designrush.com", "sortlist.com",
               "yellowpages.com", "zoominfo.com", "owler.com", "pitchbook.com", "producthunt.com",
               "techbehemoths.com", "upwork.com", "fiverr.com", "freelancer.com", "appfutura.com", "themanifest.com",
               "wellfound.com", "rocketreach.co", "apollo.io", "lusha.com", "signalhire.com", "theorg.com",
               "forbes.com", "techcrunch.com", "bloomberg.com", "wikimedia.org", "google.com", "bing.com",
               "slideshare.net", "scribd.com", "issuu.com", "pdfcoffee.com", "yelp.com", "trustpilot.com")
GENERIC_TITLES = {"home", "contact", "contact us", "about", "about us", "our team", "team", "leadership",
                  "management team", "our management team", "meet the team", "our leadership", "welcome", "index"}
LINK_RE = re.compile(r"team|leader|management|people|about|company|who-we-are|contact|founder|board|our-story|executive", re.I)
NO_PEOPLE_PATH = re.compile(r"/(blog|news|careers?|jobs?|press|insights|resources|case-stud|events?|webinar|article|post|privacy|privacy-policy|terms|legal|imprint|impressum|cookie)s?/", re.I)
EXTRA_PATHS = ("/contact-us", "/get-in-touch", "/privacy-policy", "/privacy", "/imprint", "/impressum", "/legal", "/contactus", "/contact.html", "/reach-us", "/connect", "/support")
IMG_HINT = re.compile(r"mail|contact|phone|touch", re.I)
_robots = {}


NOISE = {"w3.org", "schema.org", "googleapis.com", "gstatic.com", "cloudflare.com", "wp.com", "wordpress.org", "wordpress.com",
         "gravatar.com", "apple.com", "bit.ly", "t.co", "goo.gl", "paypal.com", "stripe.com", "mailchimp.com", "hubspot.com",
         "wa.me", "whatsapp.com", "t.me", "microsoft.com", "amazon.com", "amazonaws.com", "mozilla.org", "creativecommons.org",
         "jquery.com", "bootstrapcdn.com", "fontawesome.com", "sharethis.com", "addthis.com", "disqus.com", "calendly.com",
         "typeform.com", "forms.gle", "adobe.com", "oracle.com", "ibm.com", "sap.com"}
SECOND = {"co", "com", "org", "net", "ac", "gov", "edu", "nic"}


def reg_domain(d):
    """locations.trangotech.com -> trangotech.com ; foo.co.in stays foo.co.in"""
    d = d.lower()
    if _TLD:
        x = _TLD(d)
        if x.domain and x.suffix:
            return f"{x.domain}.{x.suffix}"
    p = d.split(".")
    if len(p) >= 3 and p[-2] in SECOND:
        return ".".join(p[-3:])
    return ".".join(p[-2:]) if len(p) >= 2 else d


def domain_of(url):
    d = urlparse(url).netloc.lower().split(":")[0]
    return d[4:] if d.startswith("www.") else d


def blocked(url_or_domain, extra=()):
    d = domain_of(url_or_domain) if "/" in url_or_domain else url_or_domain
    return any(d == s or d.endswith("." + s) for s in AGGREGATORS + tuple(extra))


def public_url(url):
    """True only for http(s) addresses on the public internet. A web page must never make this program
    request your router, localhost or anything else inside your own network."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    if os.environ.get("LEADSCOUT_ALLOW_PRIVATE") == "1":  # for the offline tests only
        return True
    try:
        infos = socket.getaddrinfo(p.hostname, None)
        return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)
    except (OSError, ValueError):
        return False


def _get(url, headers, timeout, stream=False):
    """GET that re-checks every redirect hop. Returns None if any hop leaves the public internet."""
    for _ in range(6):
        if not public_url(url):
            return None
        r = requests.get(url, headers=headers, timeout=timeout, stream=stream, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
            url = urljoin(url, r.headers["location"])
            continue
        return r
    return None


def allowed(url):
    p = urlparse(url)
    host = f"{p.scheme}://{p.netloc}"
    rp = _robots.get(host)
    if rp is None:
        rp = robotparser.RobotFileParser()
        try:
            r = _get(host + "/robots.txt", {"User-Agent": UA}, 6)
            rp.parse(r.text.splitlines() if r is not None and r.status_code == 200 else [])
        except Exception:
            rp.parse([])
        _robots[host] = rp
    return rp.can_fetch(UA, url)


def fetch(url, extra_block=()):
    if blocked(url, extra_block) or not allowed(url):
        return None
    try:
        r = _get(url, {"User-Agent": UA, "Accept-Language": "en"}, 12, stream=True)
        if r is None or r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
            return None
        return r.raw.read(1_500_000, decode_content=True).decode(r.encoding or "utf-8", errors="ignore")
    except Exception:
        return None


def analyze(html, url, region="IN"):
    """Parse a page -> dict with soup (scripts stripped), json-ld, emails, phones, org name, links."""
    soup = BeautifulSoup(html, "html.parser")
    ld = []
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            ld.append(json.loads(sc.string or ""))
        except Exception:
            pass
    raw = html.replace("\\u0040", "@").replace("&#64;", "@").replace("&#x40;", "@").replace("&commat;", "@").replace("%40", "@")
    raw_emails = set(em.EMAIL_RE.findall(raw))
    ld_emails, ld_tels = set(), []
    for blk in ld:
        stack = [blk]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                for k, v in o.items():
                    if k == "email" and isinstance(v, str):
                        ld_emails.add(v.replace("mailto:", ""))
                    elif k == "telephone" and isinstance(v, str):
                        ld_tels.append(v)
                    elif isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(o, list):
                stack.extend(o)
    cands = []
    for blk in ld:
        for node in (blk if isinstance(blk, list) else [blk]):
            if isinstance(node, dict) and str(node.get("@type", "")).lower() in ("organization", "corporation", "localbusiness") and node.get("name"):
                cands.append(str(node["name"]).strip())
    for s in soup(["script", "style", "noscript"]):
        s.extract()
    og = soup.find("meta", property="og:site_name")
    if og and og.get("content"):
        cands.append(og["content"].strip())
    if soup.title and soup.title.string:
        cands += re.split(r"\s[|\-–—:•·]\s|\.\s", soup.title.string)
    org = pick_name(cands, domain_of(url))

    em_set, tels = set(), []
    em_set |= raw_emails | ld_emails
    for a in soup.select('a[href^="mailto:"]'):
        em_set.add(a["href"][7:].split("?")[0])
    for el in soup.select("[data-cfemail]"):
        em_set.add(em.decode_cf(el["data-cfemail"]))
    for a in soup.select('a[href*="email-protection#"]'):
        em_set.add(em.decode_cf(a["href"].split("#")[-1]))
    text = em.deobfuscate(soup.get_text("\n"))
    em_set.update(re.findall(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}", text))

    def addtel(raw):
        try:
            n = phonenumbers.parse(raw, region)
            if phonenumbers.is_valid_number(n):
                f = phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
                if f not in tels:
                    tels.append(f)
        except Exception:
            pass
    for a in soup.select('a[href^="tel:"]'):
        addtel(a["href"][4:])
    for t in ld_tels:
        addtel(t)
    if re.search(r"contact", url, re.I):
        for m in phonenumbers.PhoneNumberMatcher(text, region, leniency=phonenumbers.Leniency.VALID):
            addtel(m.raw_string)
    links = []
    base = domain_of(url)
    for a in soup.find_all("a", href=True):
        u = urljoin(url, a["href"]).split("#")[0]
        if urlparse(u).scheme in ("http", "https") and domain_of(u) == base and u not in links:
            if LINK_RE.search(urlparse(u).path) or LINK_RE.search(a.get_text(" ", strip=True)):
                links.append(u)
    images = []
    for im in soup.find_all("img"):
        hint = " ".join([im.get("src") or "", im.get("alt") or "", " ".join(im.get("class") or [])])
        if IMG_HINT.search(hint) and im.get("src"):
            u = urljoin(url, im["src"])
            if u not in images and urlparse(u).scheme in ("http", "https"):
                images.append(u)
    all_links = []
    for a in soup.find_all("a", href=True):
        u = urljoin(url, a["href"]).split("#")[0]
        if urlparse(u).scheme in ("http", "https") and u not in all_links:
            all_links.append(u)
        if len(all_links) >= 600:
            break
    return dict(soup=soup, ld=ld, org=org, emails=em_set, phones=tels[:3], links=links, url=url, html=html[:400_000], images=images[:3], all_links=all_links)


def fetch_bytes(url, limit=2_000_000):
    try:
        if not allowed(url):
            return None
        r = _get(url, {"User-Agent": UA}, 12, stream=True)
        if r is None or r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
            return None
        return r.raw.read(limit, decode_content=True)
    except Exception:
        return None


def pick_name(cands, domain):
    """Choose the title segment that looks like the brand (matches the domain), not a slogan."""
    base = re.sub(r"[^a-z0-9]", "", em.sld(domain))
    best, bs = None, 0.0
    for cand in cands:
        cand = (cand or "").strip()
        if not cand or cand.lower() in GENERIC_TITLES or len(cand) > 45:
            continue
        n = re.sub(r"[^a-z0-9]", "", cand.lower())
        if not n:
            continue
        sc = difflib.SequenceMatcher(None, n, base).ratio()
        if base and (base in n or n in base):
            sc = max(sc, 0.9)
        if sc > bs:
            best, bs = cand, sc
    if best and bs >= 0.6:
        return best
    return domain.split(".")[-2 if len(domain.split(".")) > 1 else 0].replace("-", " ").title() if "." in domain else domain


def people_allowed(url):
    return not NO_PEOPLE_PATH.search(urlparse(url).path + "/")
