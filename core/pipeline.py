# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import collections, difflib, itertools, json, random, re, threading, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from . import signals, crawl, db, details, emails as em, errors, fit, need as need_mod, ocr, options, people as pp, present, profile as prof, providers as prv, render, scoring, search, verify


class Job:
    def __init__(self):
        self.reset()

    def reset(self):
        self.vid = None
        self.vis = []
        self.known = []
        self.lock = threading.Lock()
        self.seen = set()
        self.names = {}
        self.extra = collections.deque()
        self.prov = prv.Providers()
        self.places = {}  # domain -> facts from Google Places
        self.suppressed = set()  # do-not-contact emails and domains
        self.running = False
        self.stop = False
        self.failed = ""  # why the run could not work, if it could not
        self.notice = None  # message for the user after switching to dork search
        self.logs = []
        self.stats = dict(queries=0, domains=0, qualified=0, rejected=0, pages=0, people=0, A=0, B=0, C=0,
                          off_need=0, leads=0, leads_published=0, leads_route=0, leads_guess=0, directories=0, mined=0,
                          verified=0, risky=0, invalid=0, unconfirmed=0, unchecked=0, errors=0)

    def begin(self, vid, vis, known=None):
        """Mark a job as running BEFORE the background thread starts (prevents double-start races)."""
        self.reset()
        self.vid, self.vis, self.known = vid, vis, (known or vis)
        self.running = True

    def inc(self, key, n=1):
        with self.lock:
            self.stats[key] += n

    def log(self, m):
        self.logs.append(time.strftime("%H:%M:%S  ") + m)
        self.logs = self.logs[-400:]


def build_queries(p, limit, use_dorks=False):
    rnd = random.Random(11)
    cities, countries = p["cities"] or [""], p["countries"] or [""]
    disc = []
    for t in p["discovery_queries"]:
        if "{city}" in t:
            disc += [t.replace("{city}", c).replace("{country}", countries[0]) for c in cities]
        elif "{country}" in t:
            disc += [t.replace("{country}", c) for c in countries]
        else:
            disc.append(t)
    if not p["discovery_queries"]:
        disc = [f"{i} {c}".strip() for i in p["industries"] for c in cities]
    rnd.shuffle(disc)
    qs = disc
    if use_dorks:
        qs = qs + list(p["dorks"])
        fields = {"role": p["target_roles"], "industry": p["industries"] or [""], "city": cities,
                  "country": countries, "keyword": p["keywords"] or [""]}
        for t in p["dork_templates"]:
            names = re.findall(r"\{(\w+)\}", t)
            if any(n not in fields for n in names):
                continue
            combos = list(itertools.product(*[fields[n] for n in names]))
            rnd.shuffle(combos)
            for c in combos[:4]:
                q = t
                for n, v in zip(names, c):
                    q = q.replace("{" + n + "}", v)
                qs.append(re.sub(r"\s+", " ", q).strip())
    seen, out = set(), []
    for q in qs:
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out[:limit]


def ctokens(name, domain):
    return set(re.findall(r"[a-z]{3,}", name.lower())) | {em.sld(domain)}


def _skeleton(t):
    """'jawaid' and 'jawed' -> 'jwd'; 'amit' and 'ankit' stay different."""
    return t[0] + re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouyh]", "", t[1:]))


def _same_person(a, b):
    if set(a) <= set(b) or set(b) <= set(a):
        return True
    return bool(a and b) and _skeleton(a[0]) == _skeleton(b[0]) and _skeleton(a[-1]) == _skeleton(b[-1])


def dedupe_people(ppl):
    """Merge 'Asim Rais' / 'Asim Rais Siddiqui' and spelling variants ('Jawaid'/'Jawed' Gadiwala)."""
    out = []
    for x in sorted(ppl, key=lambda v: (-v["base"], -len(v["name"]))):
        toks = [t for t in re.sub(r"[^a-z ]", "", em.ascii_fold(x["name"])).split() if len(t) > 1]
        dup = None
        for q in out:
            qt = [t for t in re.sub(r"[^a-z ]", "", em.ascii_fold(q["name"])).split() if len(t) > 1]
            if toks and qt and _same_person(toks, qt):
                dup = q
                break
        if dup:
            dup["pages"] += x["pages"]
            for k in ("card_email", "card_phone", "linkedin"):
                dup[k] = dup.get(k) or x.get(k, "")
        else:
            out.append(x)
    return out


def assign_emails(ppl, named, role_emails, domain, opts, hunter_pat=None):
    used, pats = {}, []
    for p in ppl:
        p["f"], p["l"] = em.split_name(p["name"])
        p["email"], p["basis"] = "", ""
    for p in ppl:  # 0) an email sitting in the person's own card / schema data = strongest proof
        ce = em.clean_email(p.get("card_email") or "")
        if ce and em.same_family(ce.split("@")[1], domain) and not em.is_generic(ce.split("@")[0]) and ce not in used:
            p["email"], p["basis"] = ce, "found"
            p["name_conf"] += 30
            used[ce] = p
            if p["f"]:
                pat = em.match_pattern(ce.split("@")[0], p["f"], p["l"])
                if pat:
                    pats.append(pat)
    for p in ppl:  # 1) exact pattern match on an email seen on the company's own domain
        if p["email"] or not p["f"]:
            continue
        for e in sorted(named):
            if e not in used:
                pat = em.match_pattern(e.split("@")[0], p["f"], p["l"])
                if pat:
                    p["email"], p["basis"] = e, "found"
                    p["name_conf"] += 30  # an email matching the name proves the person is real
                    used[e] = p
                    pats.append(pat)
                    break
    for p in ppl:  # 2) close match (nicknames, partial surnames)
        if p["email"] or not p["f"]:
            continue
        for e in sorted(named):
            if e not in used and em.fuzzy(e.split("@")[0], p["f"], p["l"]):
                p["email"], p["basis"] = e, "fuzzy"
                used[e] = p
                break
    for e in sorted(role_emails):  # 3) founder@ / ceo@ -> the one person with that role
        keys = em.ROLE_KEYS.get(e.split("@")[0], [])
        match = [p for p in ppl if any(k in p["role"].lower() for k in keys)]
        if len(match) == 1 and not match[0]["email"]:
            match[0]["email"], match[0]["basis"] = e, "role inbox"
            used[e] = match[0]
    for p in ppl:  # 3b) an address supplied by a paid provider the user connected
        pe = em.clean_email(p.get("provider_email") or "")
        if not p["email"] and pe and em.same_family(pe.split("@")[1], domain) and pe not in used:
            p["email"], p["basis"] = pe, "provider"
            used[pe] = p
    dominant = Counter(pats).most_common(1)[0][0] if pats else hunter_pat
    mx = em.mx_ok(domain)
    for p in ppl:  # 4) pattern inferred / 5) last-resort guess
        if p["email"] or not p["f"] or not mx:
            continue
        if dominant:
            p["email"], p["basis"] = f"{em.build(dominant, p['f'], p['l'])}@{domain}", "inferred"
        elif opts.get("include_guessed"):
            p["email"], p["basis"] = f"{em.build('first.last', p['f'], p['l'])}@{domain}", "guessed"
    return [e for e in list(named) + list(role_emails) if e not in used]


def tier_of(p, has_route):
    """A = real-looking person + personal email seen on the web.
    B = real-looking person on a team page + a usable route (pattern email, company inbox or phone).
    C = weak identity (not on a team page, too many founders, same name elsewhere) or only a guess."""
    nc, b = p["name_conf"], p.get("basis", "")
    proof = b in ("found", "role inbox") or (b == "provider" and bool(p.get("verified")))
    ident = nc >= 45
    if proof and nc >= 60:
        t = "A"
    elif ident and (proof or b == "fuzzy" or has_route):
        t = "B"
    elif b or has_route:
        t = "C"
    else:
        return None
    if t in ("A", "B") and not proof and (p["ctx"] == "other" or p.get("capC")):
        t = "C"  # identity not trustworthy without an email that matches the name
    return t


ROUTE = {"found": "Personal email (seen on web)", "role inbox": "Role inbox", "fuzzy": "Personal email (close match)",
         "inferred": "Personal email (pattern inferred)", "guessed": "Guessed email (unverified)"}
FOUNDERISH = re.compile(r"founder|ceo|chief executive|managing director", re.I)


ENGINES_OK = options.ENGINES


def enrich(domain, opts, profile):
    """Look for real emails of this domain on the wider web (search-result snippets) + optional Hunter pattern.
    Escalates: one engine first; only if no personal-looking email turned up, more engines and a second query wording
    (the multi-source idea of OSINT tools like theHarvester, using the search library LeadScout already has)."""
    searx = (opts.get("searx_url") or "").strip() or None
    engines = [e for e in (opts.get("email_engines") or "duckduckgo").replace(" ", "").lower().split(",") if e in ENGINES_OK] or ["duckduckgo"]
    queries = [f'"@{domain}"', f'"@{domain}" email contact']
    if opts.get("deep_email_search", True):
        plan = [(q, None if searx else eng) for eng in (engines[:1] if searx else engines) for q in queries]
    else:
        plan = [(queries[0], None if searx else engines[0])]
    found, calls = set(), 0
    for q, eng in plan[: max(1, int(opts.get("deep_max_calls", 6)))]:
        try:
            results = search.run_query_full(q, 10, searx, profile["default_phone_region"], eng)
        except Exception:
            continue
        calls += 1
        for r in results:
            for x in em.EMAIL_RE.findall(em.deobfuscate(f"{r['title']} {r['body']}")):
                ce = em.clean_email(x)
                if ce and em.same_family(ce.split("@")[1], domain):
                    found.add(ce)
        if any(not em.is_generic(e.split("@")[0]) and e.split("@")[0] not in em.ROLE_LOCALS for e in found):
            break  # a personal-looking address reveals the pattern: no need to ask more engines
    hp = em.hunter_pattern(domain, opts["hunter_key"]) if opts.get("hunter_key") else None
    return found, hp


def _ocr_page(pg, region):
    """Read emails/phones that are shown as pictures on a page (needs rapidocr-onnxruntime)."""
    import phonenumbers
    for img in pg.get("images", []):
        data = crawl.fetch_bytes(img)
        txt = ocr.text_from_image(data) if data else ""
        if txt:
            pg["emails"] |= set(em.EMAIL_RE.findall(em.deobfuscate(txt)))
            for m in phonenumbers.PhoneNumberMatcher(txt, region, leniency=phonenumbers.Leniency.VALID):
                f = phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
                if f not in pg["phones"]:
                    pg["phones"].append(f)


def _rendered_pages(root, region, job):
    """Rescue pass for JS-heavy sites: real browser render, then read the DOM and the screenshot."""
    import phonenumbers
    pages = []
    for u, html, png in render.render([root + "/contact", root + "/contact-us", root]):
        pg = _safe_analyze(html, u, region)
        if pg is None:
            continue
        if png and ocr.available():
            txt = ocr.text_from_image(png)
            pg["emails"] |= set(em.EMAIL_RE.findall(em.deobfuscate(txt)))
            for m in phonenumbers.PhoneNumberMatcher(txt, region, leniency=phonenumbers.Leniency.VALID):
                f = phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
                if f not in pg["phones"]:
                    pg["phones"].append(f)
        pages.append(pg)
    return pages


_GENERIC_NAME = re.compile(r"\b(pvt|ltd|llc|inc|gmbh|ab|pte|limited|private|company|corp|corporation)\b", re.I)


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _name_vs_domain(name, domain):
    """How well does a company name match a website domain? 0..1"""
    clean = _norm(_GENERIC_NAME.sub("", re.sub(r"\(.*?\)", "", name)))
    base = _norm(em.sld(domain))
    if not clean or not base:
        return 0.0
    if base in clean or (len(clean) >= 5 and clean in base):
        return 0.95
    return difflib.SequenceMatcher(None, clean, base).ratio()


def _resolve_seed(seed, searx, region, engine, block):
    """A seed with a website is used as is. Otherwise search for it and take the result whose domain matches the name."""
    if seed["website"]:
        d = crawl.reg_domain(seed["website"])
        return d, f"https://{d}/"
    name = re.sub(r"\(.*?\)", "", seed["name"]).strip()
    try:
        urls = search.run_query(f'{name} {seed["city"]} official website'.strip(), 8, searx, region, engine)
    except Exception:
        return "error"  # search engine hiccup (rate limit): the seed is retried later, never dropped for this
    best, score = None, 0.0
    for u in urls:
        d = crawl.reg_domain(crawl.domain_of(u))
        if not d or crawl.blocked(d, block) or d in crawl.NOISE:
            continue
        s = _name_vs_domain(name, d)
        if s > score:
            best, score = (d, f"https://{d}/"), s
    return best if score >= 0.6 else None


def _safe_analyze(html, url, region):
    """A page that cannot be parsed is skipped (and recorded); it never stops the company or the run."""
    try:
        return crawl.analyze(html, url, region)
    except Exception as e:
        errors.record(f"reading page {url}", e)
        return None


def _guarded_company(domain, url, profile, opts, job, role_re):
    """One company going wrong must never stop the others."""
    try:
        process_company(domain, url, profile, opts, job, role_re)
    except Exception as e:
        errors.record(f"company {domain}", e)
        job.inc("errors")
        job.log(f"  ⚠ {domain}: skipped because of an error ({type(e).__name__}: {str(e)[:90]})")


def _mine_directory(job, url, home, domain, block, region, opts):
    """A directory / 'top companies' page is not a customer, but it LISTS hundreds of them: queue the companies it links to."""
    if not opts.get("mine_directories", True):
        return 0
    pages = [home]
    if urlparse(url).path not in ("", "/"):
        h = crawl.fetch(url, block)  # the exact listing page the search engine returned
        if h:
            pg2 = _safe_analyze(h, url, region)
            if pg2:
                pages.append(pg2)
    cand = {}
    for pg in pages:
        for link in pg["all_links"]:
            d = crawl.reg_domain(crawl.domain_of(link))
            if d and d != domain and "." in d and not crawl.blocked(d, block) and d not in crawl.NOISE:
                cand.setdefault(d, f"https://{d}/")
    added = 0
    with job.lock:
        for d, u in list(cand.items())[:80]:
            if d not in job.seen:
                job.seen.add(d)
                job.extra.append((d, u))
                added += 1
    job.inc("directories")
    job.inc("mined", added)
    return added


def _lead_class(x, direct, inboxes, phones):
    """A lead = a real-looking decision maker we can reach in SOME way (published/verified email, phone, company inbox,
    or even only an unverified guessed email). Returns 'published' | 'route' | 'guess' | None."""
    published = bool(x["email"]) and (x["basis"] in ("found", "role inbox", "fuzzy")
                                      or (x["basis"] == "provider" and bool(x.get("verified"))))
    guess = bool(x["email"]) and not published
    route = bool(direct or inboxes or phones)
    ident = x["name_conf"] >= 45 and not x.get("capC") and x["ctx"] != "other"
    if not ident or not (published or guess or route):
        return None
    return "published" if published else ("route" if route else "guess")


def process_company(domain, url, profile, opts, job, role_re):
    block = tuple(profile["exclude_domains"])
    if domain in job.suppressed:
        job.log(f"  – {domain}: on your do-not-contact list, skipped")
        return
    region = details.region_for(domain, profile["default_phone_region"])
    root = f"https://{domain}"
    html = crawl.fetch(root, block)
    if not html:
        pu = urlparse(url)
        alt = f"{pu.scheme}://{pu.netloc}"
        if alt != root:
            root, html = alt, crawl.fetch(alt, block)
    if not html and opts.get("render") and render.available():
        r = render.render([root], screenshot=False)
        html = r[0][1] if r else None
    if not html:
        job.log(f"  ✗ {domain}: could not open homepage")
        return
    home = _safe_analyze(html, root, region)
    if home is None:
        job.log(f"  ✗ {domain}: the homepage could not be read")
        return
    score, reasons, size, geo = fit.score(home["soup"], domain, profile)
    base = dict(version_id=job.vid, domain=domain, name=home["org"], fit=score, reasons=reasons, size_hint=str(size or ""),
                geo=geo, phone="", inboxes="", source_url=url)
    if profile.get("require_english"):
        lang = fit.english_status(home["soup"])
        if lang == "not_english":
            job.inc("rejected")
            db.save_company(dict(base, status="rejected", reasons=(reasons + "; website is not in English and no English version was found").strip("; ")))
            job.log(f"  ✗ {home['org']} ({domain}): not English (no English version found)")
            return
        if lang == "has_english_version":
            reasons = (reasons + "; English version available").strip("; ")
            base["reasons"] = reasons
    if fit.is_directory(home["soup"], domain):
        n = _mine_directory(job, url, home, domain, block, region, opts)
        job.inc("rejected")
        db.save_company(dict(base, status="rejected", reasons=f"directory/listing site: {n} company links queued for checking"))
        job.log(f"  ◆ {home['org']} ({domain}) is a directory: {n} company links queued")
        return
    if score < opts["min_fit"]:
        job.inc("rejected")
        db.save_company(dict(base, status="rejected"))
        job.log(f"  ✗ {home['org']} ({domain}) fit {score}: {reasons}")
        return
    job.inc("qualified")
    job.log(f"  ✓ {home['org']} ({domain}) fit {score}: {reasons}")

    use_ocr = opts.get("ocr", True) and ocr.available()
    region_pages = [home]
    seen = {root, root + "/"}

    def visit(u):
        if u in seen or crawl.domain_of(u) != domain and crawl.reg_domain(crawl.domain_of(u)) != domain:
            return
        seen.add(u)
        time.sleep(0.5)
        h = crawl.fetch(u, block)
        if h:
            pg = _safe_analyze(h, u, region)
            if pg is None:
                return
            if use_ocr and pg["images"]:
                _ocr_page(pg, region)
            region_pages.append(pg)

    main = home["links"] + [f"{root}{x}" for x in ("/team", "/about", "/about-us", "/leadership", "/contact")]
    for u in main:
        if len(region_pages) > opts["max_pages"] or job.stop:
            break
        visit(u)
    if use_ocr and home["images"]:
        _ocr_page(home, region)

    def has_outreach_email(pgs):
        for pg in pgs:
            for x in pg["emails"]:
                ce = em.clean_email(x)
                if ce and em.same_family(ce.split("@")[1], domain) and em.is_outreach(ce.split("@")[0]):
                    return True
        return False

    if not has_outreach_email(region_pages):  # privacy / imprint / legal pages often hold the real contact email
        for x in crawl.EXTRA_PATHS[:8]:
            if job.stop or has_outreach_email(region_pages):
                break
            visit(root + x)
    job.inc("pages", len(region_pages))

    toks = ctokens(home["org"], domain)
    roles_order = {r.lower(): i for i, r in enumerate(profile["target_roles"])}

    def assemble(pages):
        all_emails, phones, found = set(), [], {}
        for pg in pages:
            all_emails |= pg["emails"]
            phones.extend(x for x in pg["phones"] if x not in phones)
            if crawl.people_allowed(pg["url"]):
                try:
                    people_here = pp.extract_people(pg["soup"], pg["ld"], role_re, toks, pg["url"])
                except Exception as e:
                    errors.record(f"finding people on {pg['url']}", e)
                    people_here = []
                for person in people_here:
                    k = person["name"].lower()
                    if k in found:
                        found[k]["pages"] += 1
                        if person["base"] > found[k]["base"]:
                            found[k].update(base=person["base"], ctx=person["ctx"], source_url=pg["url"])
                        for kk in ("card_email", "card_phone", "linkedin"):
                            found[k][kk] = found[k].get(kk) or person.get(kk, "")
                    else:
                        found[k] = dict(person, pages=1, source_url=pg["url"])
        return all_emails, phones, found

    all_emails, phones, found = assemble(region_pages)
    if opts.get("render") and render.available():
        fam0 = {e for e in (em.clean_email(x) for x in all_emails) if e and em.same_family(e.split("@")[1], domain)}
        if not fam0 and not phones:  # nothing found -> maybe a JavaScript-rendered site
            region_pages += _rendered_pages(root, region, job)
            all_emails, phones, found = assemble(region_pages)

    try:
        facts = details.extract(region_pages, domain, profile, region)
    except Exception as e:
        errors.record(f"company details of {domain}", e)
        facts = {}
    details.merge(facts, job.places.get(domain))
    if job.prov.has("apollo_key") and not job.stop:
        details.merge(facts, job.prov.company(domain))
    if facts.get("places_phone"):
        info = details.phone_info(facts.pop("places_phone"), region)
        if info and info["number"] not in phones:
            phones.append(info["number"])

    ppl = dedupe_people(list(found.values()))
    ppl = sorted(ppl, key=lambda x: (-x["base"], roles_order.get(x["role"].lower(), 99)))[:6]
    ppl.sort(key=lambda x: roles_order.get(x["role"].lower(), 99))
    for x in ppl:
        x["name_conf"] = x["base"] + (25 if pp.name_known(x["name"]) else 0) + (10 if x["pages"] > 1 else 0)

    if not job.stop:  # people from the user's own Hunter / Apollo keys
        for r in job.prov.people(domain, profile["target_roles"]):
            have = next((x for x in ppl if _same_person(em.ascii_fold(x["name"]).split(), em.ascii_fold(r["name"]).split())), None)
            if have is None:
                have = dict(name=r["name"], role=r["role"], base=50, name_conf=60, pages=1, ctx="provider",
                            source_url="", card_email="", card_phone=r["phone"], linkedin=r["linkedin"])
                ppl.append(have)
            else:
                have["name_conf"] += 15  # two independent sources name this person
                have["linkedin"] = have.get("linkedin") or r["linkedin"]
            if r["email"] and not have.get("provider_email"):
                have.update(provider_email=r["email"], verified=r["verified"], provider=r["provider"])
    big = [x for x in ppl if FOUNDERISH.search(x["role"])]
    if len(big) > 3:  # 4+ "founders/CEOs" at one small company = clients, investors or a directory
        for x in big:
            x["capC"] = True

    hunter_pat = None
    if ppl and opts.get("enrich", True) and not job.stop:
        web, hunter_pat = enrich(domain, opts, profile)
        all_emails |= web
    fam = {e for e in (em.clean_email(x) for x in all_emails) if e and em.same_family(e.split("@")[1], domain)}
    generic = {e for e in fam if em.is_generic(e.split("@")[0])}
    roles_e = {e for e in fam if e.split("@")[0] in em.ROLE_LOCALS}
    named = fam - generic - roles_e
    left = assign_emails(ppl, named, roles_e, domain, opts, hunter_pat)
    for x in ppl:  # a connected email finder fills the gaps and replaces mere guesses
        if job.stop or x["basis"] not in ("", "inferred", "guessed"):
            continue
        hit = job.prov.find_email(x["name"], domain)
        if hit and em.clean_email(hit[0]):
            x.update(email=em.clean_email(hit[0]), basis="provider", verified=hit[1], provider=hit[2])
    usable = [e for e in (generic | set(left)) if em.is_outreach(e.split("@")[0])]
    inboxes = sorted(usable, key=em.rank_inbox)
    has_route = bool(inboxes or phones)

    facts["emails"] = [{"email": e, "department": details.department(e.split("@")[0])}
                       for e in sorted(fam, key=em.rank_inbox) if e not in job.suppressed][:12]
    facts["phones"] = [i for i in (details.phone_info(p, region) for p in phones[:6]) if i]
    inboxes = [e for e in inboxes if e not in job.suppressed]
    if not job.stop:
        try:
            facts["signals"] = signals.detect(region_pages, domain, block)
        except Exception as e:
            errors.record(f"buying signals of {domain}", e)
    base["details"] = json.dumps(facts, ensure_ascii=False)
    nd, kinds, _prio = need_mod.parse(opts)
    saved = 0
    for x in ppl:
        direct = ""
        if x.get("card_phone"):
            import phonenumbers
            try:
                n = phonenumbers.parse(x["card_phone"], region)
                if phonenumbers.is_valid_number(n):
                    direct = phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
            except Exception:
                pass
        if x["email"] in job.suppressed:
            continue
        t = tier_of(x, has_route or bool(direct))
        if not t:
            continue
        email_ok = (bool(x["email"]) and "p" in kinds) or (bool(inboxes) and "i" in kinds)
        phone_ok = bool(direct or phones)
        meets = nd == "any" or (nd == "email" and email_ok) or (nd == "phone" and phone_ok) or (nd == "both" and email_ok and phone_ok)
        if x["email"]:
            route = ROUTE.get(x["basis"])
        elif direct:
            route = "Direct phone"
        else:
            route = f"Company inbox: {inboxes[0]}" if inboxes else "Company phone"
        flags = ""
        if x["ctx"] == "other":
            flags += "not on a team page; "
        if x.get("capC"):
            flags += "many founders listed (likely clients/directory); "
        if x["basis"] == "guessed":
            flags += "email is a guess; "
        confirmed = x["basis"] == "provider" and x.get("verified")
        if not x["email"]:
            check = ""
        elif confirmed:
            check = "valid"
        else:
            check = "pending" if opts.get("verify", True) else "unchecked"
        rec = dict(version_id=job.vid, domain=domain, name=x["name"], role=x["role"], email=x["email"],
                   basis=x["basis"] or "none", smtp="", tier=t, name_conf=x["name_conf"],
                   source_url=x["source_url"], route=route, flags=flags, direct_phone=direct,
                   verify=check, verify_detail=f"{x.get('provider')} reports this mailbox as verified" if confirmed else "",
                   linkedin=x.get("linkedin", ""), seniority=scoring.seniority(x["role"]),
                   department=scoring.department(x["role"]), provider=x.get("provider", ""),
                   confidence=scoring.confidence(x, check))
        if db.add_person(rec):
            saved += 1
            job.inc("people")
            job.inc(t)
            cls = _lead_class(x, direct, inboxes, phones)
            counted = bool(cls and meets)
            key, exempt = x["name"].lower(), x["basis"] in ("found", "role inbox") or bool(confirmed)
            with job.lock:  # the same name at several companies = placeholder: stops counting (as in the final results)
                doms = job.names.setdefault(key, {})
                doms[domain] = (cls if counted else None, exempt)
                if len(doms) > 1:
                    for d2, (c2, ex2) in list(doms.items()):
                        if c2 and not ex2:
                            job.stats["leads"] -= 1
                            job.stats["leads_" + c2] -= 1
                            doms[d2] = (None, ex2)
                    if not exempt:
                        counted = False
                if counted:
                    job.stats["leads"] += 1  # counts toward your target
                    job.stats["leads_" + cls] += 1
            if not meets:
                job.inc("off_need")  # kept, just hidden by your Step 3 filter
    if not saved and not inboxes and not phones:
        db.save_company(dict(base, status="no_contact", reasons=(reasons + "; no contact found on crawled pages").strip("; ")))
        job.log("    no contacts found, dropped")
        return
    db.save_company(dict(base, phone=", ".join(phones[:2]), inboxes=", ".join(inboxes[:6]), status="qualified"))
    job.log(f"    → {saved} people, {len(inboxes)} inbox(es), {len(phones)} phone(s)")


def fallback_reason(job):
    """Why auto search did not deliver, or '' when it did (or the user stopped it)."""
    if job.stop:
        return ""
    if job.failed:
        return job.failed
    if job.stats["leads"] == 0:
        if job.stats["domains"] == 0:
            return "the search engines returned no new companies"
        if job.stats["qualified"] == 0:
            return "no company that was found matched your profile"
        return "no usable lead was found at the matching companies"
    return ""


def run(profile, opts, job, vid, vis, known=None, after=None):
    """Safe entry point. Whatever goes wrong (old saved profile, bad option, bug), the job is always marked as
    finished, so the app can never get stuck on 'a search is already running'."""
    try:
        if not job.running:
            job.begin(vid, vis, known)
        try:
            _run(prof.normalize(profile), options.clean(opts), job)
        except Exception as e:
            errors.record("search run", e)
            job.inc("errors")
            job.failed = f"auto search stopped with an error ({type(e).__name__})"
            job.log(f"ERROR: {type(e).__name__}: {e} (details are saved in leadscout.log)")
        if after:
            after(job)
    except Exception as e:
        errors.record("after the search", e)
        job.inc("errors")
    finally:
        job.running = False


def _run(profile, opts, job):
    """Target-driven search: keeps going (queries, then companies mined from directory pages) until the number of
    leads you asked for is reached, the queries run out, or you press Stop. Nothing is discarded along the way."""
    searx = (opts.get("searx_url") or "").strip() or None
    opts = dict(opts)
    job.prov = prv.Providers(opts, job.log)
    job.suppressed = db.suppressed()
    if job.prov.active():
        job.log("Your connected providers: " + ", ".join(job.prov.active())
                + f" (limit {job.prov.cap} companies or people per provider this run)")
    opts.setdefault("min_fit", 45)
    opts.setdefault("max_pages", 6)
    block = tuple(profile["exclude_domains"])
    role_re = pp.build_role_re(profile["target_roles"])
    region = profile["default_phone_region"]
    target = int(opts.get("target_leads") or 0)
    per_query = int(opts.get("results_per_query", 10))
    engines = [e for e in (opts.get("discovery_engines") or "duckduckgo").replace(" ", "").lower().split(",") if e in ENGINES_OK] or ["duckduckgo"]
    goal = f"/{target}" if target else ""

    def reached():
        return bool(target) and job.stats["leads"] >= target

    def run_batch(batch):
        if not batch:
            return
        with ThreadPoolExecutor(max_workers=int(opts.get("workers", 3))) as ex:
            futs = [ex.submit(db.bind(_guarded_company), d, u, profile, opts, job, role_re) for d, u in batch]
            for f in futs:
                try:
                    f.result()
                except Exception as e:  # (kept as a last safety net)
                    errors.record("batch", e)
                    job.inc("errors")

    def drain():
        """Companies found on directory pages are checked just like search results."""
        while job.extra and not job.stop and not reached():
            with job.lock:
                batch = [job.extra.popleft() for _ in range(min(9, len(job.extra)))]
            batch = [(d, u) for d, u in batch if not db.has_company(d, job.known or job.vis)]
            job.inc("domains", len(batch))
            run_batch(batch)
            job.log(f"  leads so far: {job.stats['leads']}{goal}  (from directory pages, {len(job.extra)} still queued)")

    seed_q = collections.deque(profile.get("seeds", []))

    def drain_seeds():
        """Your own list of companies goes first: each one is found (by website or by name) and checked like any other."""
        n = 0
        while seed_q and not job.stop and not reached():
            batch = []
            while seed_q and len(batch) < 9:
                s = seed_q.popleft()
                r = _resolve_seed(s, searx, region, engines[n % len(engines)] if not searx else None, block)
                n += 1
                if r == "error":
                    s["tries"] = s.get("tries", 0) + 1
                    if s["tries"] < 3:
                        seed_q.append(s)  # try again after the others
                        time.sleep(8)
                        continue
                    r = None
                if not r:
                    job.log(f"  seed not found: {s['name']}")
                    continue
                d, u = r
                with job.lock:
                    if d in job.seen or db.has_company(d, job.known or job.vis):
                        continue
                    job.seen.add(d)
                batch.append((d, u))
            job.inc("domains", len(batch))
            run_batch(batch)
            job.log(f"  seeds: leads so far {job.stats['leads']}{goal} ({len(seed_q)} seed companies left)")

    try:
        if seed_q:
            job.log(f"{len(seed_q)} seed companies from your profile are checked first")
            drain_seeds()
        qs = build_queries(profile, int(opts.get("max_queries", 150)), use_dorks=bool(searx))
        job.log(f"{len(qs)} discovery queries" + (" (incl. dorks via SearxNG)" if searx else "")
                + (f" | target: {target} leads" if target else ""))
        empty_in_a_row = 0
        for i, q in enumerate(qs):
            if empty_in_a_row >= 4:
                job.failed = "the search engines are refusing or returning nothing (4 queries in a row)"
                job.log("Search engines are not answering. Stopping auto search.")
                break
            if job.stop or reached():
                break
            job.inc("queries")
            urls, used = [], []
            for eng in ([None] if searx else [engines[(i + k) % len(engines)] for k in range(min(2, len(engines)))]):
                used.append(eng or "SearxNG")
                try:
                    got = search.run_query(q, per_query, searx, region, eng)
                except Exception as e:
                    job.log(f"  search failed on {eng or 'SearxNG'} ({type(e).__name__})")
                    continue
                urls += [u for u in got if u not in urls]  # results of all engines tried are combined
                if len(urls) >= 3:
                    break  # enough results; otherwise the next engine also gets a try
            job.log(f"Search [{'+'.join(used)}]: {q}")
            if job.prov.has("brave_key"):
                got = job.prov.brave_search(q, per_query)
                used.append("Brave API")
                urls += [u for u in got if u not in urls]
            if job.prov.has("places_key") and not re.match(r"(top|best|list)\b|.*\b(list|directory)\b", q, re.I):
                for hit in job.prov.places(q, region):
                    d = crawl.reg_domain(crawl.domain_of(hit["website"]))
                    job.places.setdefault(d, hit["extra"])
                    urls.append(hit["website"])
                used.append("Google Places")
            batch = []
            for u in urls:
                d = crawl.reg_domain(crawl.domain_of(u))
                with job.lock:
                    if not d or d in job.seen or crawl.blocked(d, block) or db.has_company(d, job.known or job.vis):
                        continue
                    job.seen.add(d)
                batch.append((d, u))
            job.inc("domains", len(batch))
            run_batch(batch)
            drain()
            job.log(f"  leads so far: {job.stats['leads']}{goal}")
            empty_in_a_row = 0 if urls else empty_in_a_row + 1
            if not urls:
                time.sleep(8)
            time.sleep(float(opts.get("delay", 3)))
        drain()
        if reached():
            job.log(f"Target reached: {job.stats['leads']}{goal} leads.")
        elif not job.stop:
            job.log(f"Searches finished with {job.stats['leads']}{goal} leads. To find more: raise 'Max search queries', "
                    f"add more cities/queries to your profile, or lower 'Min company fit'.")
        for step, fn in (("duplicate-name check", lambda: db.flag_duplicate_names(job.vid, job.vis)),
                         ("email verification", lambda: (opts.get("verify", True) and not job.stop) and verify_phase(job, opts)),
                         ("final count", lambda: _recount(job, opts))):
            try:
                fn()
            except Exception as e:  # a failing finishing step must not lose the results already found
                errors.record(step, e)
                job.inc("errors")
                job.log(f"  ⚠ {step} failed ({type(e).__name__}); your leads are saved")
        job.log("Stopped by user." if job.stop else "Finished.")
    except Exception as e:
        errors.record("search loop", e)
        job.inc("errors")
        job.failed = f"auto search stopped with an error ({type(e).__name__})"
        job.log(f"ERROR: {type(e).__name__}: {e} (details are saved in leadscout.log)")


def _recount(job, opts):
    """Final numbers straight from the stored data (after duplicate-name checks and verification)."""
    rows = [r for r in present.lead_rows(db.people([job.vid], "ABC")) if r["version_id"] == job.vid]
    rows = need_mod.apply(rows, opts)
    s = {"verified": 0, "route": 0, "guess": 0}
    for r in rows:
        s[r["group"]] += 1
    job.stats["leads"] = len(rows)
    job.stats["leads_published"], job.stats["leads_route"], job.stats["leads_guess"] = s["verified"], s["route"], s["guess"]
    target = int(opts.get("target_leads") or 0)
    job.log(f"FINAL: {len(rows)}{'/' + str(target) if target else ''} leads: {s['verified']} with verified/published email, "
            f"{s['route']} reachable by company inbox/phone, {s['guess']} with only an unverified guessed email.")


def verify_phase(job, opts):
    """Check every email. Your own verifier first (Reacher, ZeroBounce, MillionVerifier), then the local open-source
    engine when port 25 is open, then your SOCKS5 proxy, then Hunter over HTTPS.
    Slow and capped on purpose (protects your IP reputation / your free API quota)."""
    key = (opts.get("hunter_key") or "").strip()
    proxy = (opts.get("socks_proxy") or "").strip()
    rows = db.pending_verify(job.vis)
    if not rows:
        return
    em.reset_port25()
    verify.reset_hunter()
    if proxy:
        from . import smtp_proxy
        smtp_proxy.reset()
    if not job.prov.active():
        job.prov = prv.Providers(opts, job.log)
    r = "provider" if job.prov.verifier() else verify.route(key, proxy)
    if r is None:
        job.log("WARNING: outbound port 25 is blocked on this network, and neither a working SOCKS5 proxy nor a Hunter API key was given, "
                "so emails cannot be verified. Guesses stay under Results > Unconfirmed as 'Not verified'. To check them: enter a Hunter key on the API search page "
                "or a SOCKS5 proxy in Settings, or use another network, then press Verify emails under Results.")
        if proxy:
            job.log("  (the proxy you entered could not reach a mail server on port 25)")
        for x in rows:
            db.set_verify(x["id"], "unchecked", "Could not verify: port 25 blocked, no working proxy, no Hunter key")
        job.stats["unchecked"] += len(rows)
        return
    cap = int(opts.get("api_verify_cap", 40)) if r in ("hunter", "provider") else int(opts.get("max_verify", 150))
    todo, rest = rows[:cap], rows[cap:]
    for x in rest:
        db.set_verify(x["id"], "unchecked", f"Not verified: this run's limit of {cap} was reached (best leads are checked first)")
    job.stats["unchecked"] += len(rest)
    if r == "provider":
        job.log(f"Verifying {len(todo)} email(s) with your connected verifier...")
    elif r == "local":
        job.log(f"Verifying {len(todo)} email(s) with the open-source mail-server checker...")
    elif r == "proxy":
        job.log(f"Port 25 is blocked here, so {len(todo)} guessed email(s) are verified through your SOCKS5 proxy (unlimited, checked slowly)...")
    else:
        job.log(f"Port 25 is blocked, so Hunter's verifier is used over HTTPS: {len(todo)} email(s) this run (limit {cap}; free plan = 50 per month). Best leads first.")
    key_map = {"valid": "verified", "risky": "risky", "invalid": "invalid", "unknown": "unconfirmed", "unchecked": "unchecked"}

    def one(x):
        if job.stop:
            return
        try:
            st, detail = job.prov.verify(x["email"]) or verify.check(x["email"], key, proxy)
            db.set_verify(x["id"], st, detail)
            job.stats[key_map.get(st, "unconfirmed")] += 1
            job.log(f"  {x['email']}: {st}" + (f" ({detail[:70]})" if st != "valid" else ""))
        except Exception as e:
            errors.record(f"verifying {x.get('email')}", e)
            job.inc("errors")
    with ThreadPoolExecutor(max_workers=3 if r in ("local", "provider") else 2) as ex:
        list(ex.map(db.bind(one), todo))


def verify_only(job, vid, opts):
    """'Verify now' button: re-run verification for guessed emails that are not verified yet."""
    if not job.running:
        job.begin(vid, db.visible(vid))
    try:
        verify_phase(job, options.clean(opts))
        job.log("Verification finished.")
    except Exception as e:
        errors.record("verification", e)
        job.inc("errors")
        job.log(f"ERROR: {type(e).__name__}: {e} (details are saved in leadscout.log)")
    finally:
        job.running = False
