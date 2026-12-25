# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
""" "Why this lead": why the company fits, why now, who to approach and the best way to reach them."""


def best_way(p):
    """(how, value, warning) for one person, most reliable first."""
    email, unsure = p.get("email", ""), p.get("email_status") in ("Unconfirmed", "Not verified", "Not verified yet", "Could not confirm")
    if email and not unsure:
        return "Email", email, p.get("email_status", "")
    if p.get("direct_phone"):
        return "Direct phone", p["direct_phone"], ""
    if p.get("inbox"):
        return "Company inbox", p["inbox"], "Ask for them by name"
    if p.get("phone"):
        return "Company phone", p["phone"], "Ask for them by name"
    if p.get("linkedin"):
        return "LinkedIn", p["linkedin"], ""
    if email:
        return "Unconfirmed email", email, "Verify it before sending"
    return "No contact found", "", ""


def build(domain, name, company, leads):
    """company: the stored company row (may be {}). leads: every lead row of the project."""
    here = [x for x in leads if (x.get("domain") == domain if domain else x.get("name") == name)]
    people = []
    for x in here:
        how, value, warning = best_way(x)
        people.append(dict(name=x.get("name", ""), role=x.get("role", ""), how=how, value=value, warning=warning,
                           confidence=x.get("confidence"), key=x.get("lead_key"), status=x.get("lead_status"),
                           note=x.get("note", ""), follow_up=x.get("follow_up", ""), source=x.get("source_url", "")))
    chosen = next((p for p in people if p["name"] == name), people[0] if people else None)
    first = here[0] if here else {}
    signals = company.get("signals") or first.get("signals") or []
    why = [x.strip() for x in str(company.get("reasons") or "").split(";") if x.strip()]
    return {"domain": domain, "company": company.get("name") or first.get("company") or domain or name,
            "fit": company.get("fit") or None, "why": why, "signals": signals,
            "about": company.get("description") or "", "industry": company.get("industry") or first.get("industry") or "",
            "city": company.get("city") or first.get("city") or "", "employees": company.get("employees") or "",
            "person": chosen, "others": [p for p in people if p is not chosen][:6]}
