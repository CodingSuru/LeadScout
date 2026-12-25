# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""API search: finds leads using ONLY the services whose keys the user entered. No website is crawled and no free
search engine is used."""
import json

from . import crawl, db, details, emails as em, errors, pipeline, providers as prv, scoring, verify

DEFAULT_ROLES = ["Founder", "Co-founder", "CEO", "Managing Director", "CTO", "COO"]


def check(opts, domains):
    """A plain-language reason why an API search cannot start, or None."""
    p = prv.Providers(opts)
    finds_companies = p.has("places_key") or p.has("brave_key")
    finds_people = p.has("hunter_key") or p.has("apollo_key")
    if not (finds_companies or finds_people):
        return "Enter at least one of these keys: Google Places, Brave, Hunter or Apollo."
    if not domains and not finds_companies:
        return "Hunter and Apollo need company websites. Type some, or add a Google Places or Brave key to find companies."
    if domains and not (finds_people or p.has("places_key")):
        return "Add a Hunter or Apollo key to get people for these websites."
    return None


def to_domains(values):
    out = []
    for v in values:
        v = str(v).strip().lower()
        if "." in v and " " not in v:
            d = crawl.reg_domain(crawl.domain_of(v if "//" in v else "https://" + v))
            if d and d not in out:
                out.append(d)
    return out[:500]


def _targets(prov, industry, place, domains, region, job):
    """{domain: facts already known about it}"""
    if domains:
        return {d: {} for d in domains}
    found = {}
    queries = [f"{industry} in {place}".strip(), f"best {industry} {place}".strip(), f"{industry} companies {place}".strip()]
    for q in queries:
        if job.stop:
            break
        job.inc("queries")
        if prov.has("places_key"):
            for hit in prov.places(q, region):
                found.setdefault(crawl.reg_domain(crawl.domain_of(hit["website"])), hit["extra"])
        if prov.has("brave_key"):
            for url in prov.brave_search(q, 20):
                found.setdefault(crawl.reg_domain(crawl.domain_of(url)), {})
        job.log(f"API company search: {q} -> {len(found)} companies so far")
    return found


def _company(domain, extra, prov, roles, region, job, vid):
    facts = {"addresses": [], "social": {}, "registration": {}, "technology": []}
    details.merge(facts, extra)
    if prov.has("apollo_key"):
        details.merge(facts, prov.company(domain))
    phone = details.phone_info(facts.pop("places_phone", ""), details.region_for(domain, region))
    facts["phones"] = [phone] if phone else []
    people = prov.people(domain, roles)
    for x in people:
        if not x["email"] and not job.stop:
            hit = prov.find_email(x["name"], domain)
            if hit:
                x.update(email=hit[0], verified=hit[1], provider=hit[2])
    name = extra.get("name") or domain.split(".")[0].replace("-", " ").title()
    facts["mail_provider"] = details.mail_provider(domain)
    stop = job.suppressed
    saved = 0
    for r in people:
        email = em.clean_email(r["email"]) or ""
        if email in stop:
            continue
        x = dict(name=r["name"], ctx="provider", pages=1, basis="provider" if email else "", verified=r["verified"],
                 name_conf=60, role=r["role"])
        tier = pipeline.tier_of(x, bool(phone)) or "C"
        check_state = "valid" if email and r["verified"] else ("pending" if email else "")
        if db.add_person(dict(version_id=vid, domain=domain, name=r["name"], role=r["role"], email=email,
                              basis=x["basis"] or "none", smtp="", tier=tier, name_conf=60, source_url="",
                              route="", flags="", direct_phone=r.get("phone") or "", verify=check_state,
                              verify_detail=f"{r['provider']} reports this mailbox as verified" if check_state == "valid" else "",
                              linkedin=r.get("linkedin", ""), seniority=scoring.seniority(r["role"]),
                              department=scoring.department(r["role"]), provider=r["provider"],
                              confidence=scoring.confidence(x, check_state))):
            saved += 1
            job.inc("people")
            job.inc("leads")
    facts["emails"] = []
    has_data = saved or phone or facts["addresses"]
    db.save_company(dict(version_id=vid, domain=domain, name=name, fit=0, reasons="Found with your API keys", size_hint="",
                         geo="", phone=phone["number"] if phone else "", inboxes="", source_url=f"https://{domain}",
                         status="qualified" if has_data else "no_contact", source="api",
                         details=json.dumps(facts, ensure_ascii=False)))
    job.inc("qualified" if has_data else "rejected")
    job.log(f"  {domain}: {saved} people" + (", phone" if phone else ""))


def run(opts, job, vid, known, industry, place, domains, roles=None, region="IN", exclude=()):
    try:
        prov = job.prov = prv.Providers(opts, job.log)
        job.suppressed = db.suppressed()
        job.log("API search with: " + ", ".join(prov.active()))
        targets = _targets(prov, industry, place, domains, region, job)
        done = 0
        for domain, extra in targets.items():
            if job.stop or done >= prov.cap:
                break
            if (not domain or domain in job.suppressed or crawl.blocked(domain, tuple(exclude)) or domain in crawl.NOISE
                    or db.has_company(domain, known)):
                continue
            done += 1
            job.inc("domains")
            try:
                _company(domain, extra, prov, roles or DEFAULT_ROLES, region, job, vid)
            except Exception as e:
                errors.record(f"API search {domain}", e)
                job.inc("errors")
        for row in db.pending_verify([vid]):  # only the user's own verification services
            if job.stop:
                break
            result = prov.verify(row["email"])
            if not result and opts.get("hunter_key"):
                result = verify.check_hunter(row["email"], opts["hunter_key"])
            if not result:
                break
            db.set_verify(row["id"], *result)
        if prov.dead:
            job.log("Stopped providers: " + "; ".join(f"{prv.NAMES[k]} ({v})" for k, v in prov.dead.items()))
        job.log(f"API search finished: {job.stats['people']} people at {job.stats['qualified']} companies.")
    except Exception as e:
        errors.record("API search", e)
        job.inc("errors")
        job.log(f"ERROR: {type(e).__name__} (details are in leadscout.log)")
    finally:
        job.running = False
