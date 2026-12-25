# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""How rows are shown.
Published emails (the company's own pages, public search results, role inboxes) and confirmed addresses go to
'Decision makers'. Guesses and unconfirmed provider addresses go to 'Unconfirmed emails' with their check result.
An address that failed verification is never offered as a way to reach someone."""
import json

PUBLISHED = {"found", "role inbox", "fuzzy"}
UNCONFIRMED = {"inferred", "guessed", "provider"}
VERIFIED = "Verified \u2713"
CONFIRMED = (VERIFIED, "Published online")
LABEL = {"valid": VERIFIED, "risky": "Risky (catch-all)", "invalid": "Invalid \u2717",
         "unknown": "Could not confirm", "unchecked": "Not verified", "pending": "Not verified yet", "": "Not verified"}
HOW = {"inferred": "Pattern inferred from this company's published emails", "guessed": "Plain first.last guess (no pattern known)",
       "provider": "Supplied by a provider you connected"}
ROUTE = {"found": "Personal email (seen on web)", "role inbox": "Role inbox", "fuzzy": "Personal email (close match)"}


def _first(s):
    return (s or "").split(",")[0].strip()


def company_fields(raw):
    """The stored company facts as flat columns."""
    try:
        d = json.loads(raw or "{}")
    except ValueError:
        d = {}
    a = (d.get("addresses") or [{}])[0]
    social = d.get("social") or {}
    phones = d.get("phones") or []
    signals = d.get("signals") or []
    return {"signals": signals, "signal_text": "; ".join(f"{s['type']}: {s['text']}" for s in signals),
            "signal_link": signals[0]["url"] if signals else "",
            "address": a.get("full", ""), "city": a.get("city", ""), "state": a.get("state", ""),
            "postal_code": a.get("postal_code", ""), "country": a.get("country", ""),
            "other_locations": " | ".join(x.get("full", "") for x in (d.get("addresses") or [])[1:]),
            "description": d.get("description", ""), "legal_name": d.get("legal_name", ""), "industry": d.get("industry", ""),
            "employees": d.get("employees", ""), "founded": d.get("founded", ""), "revenue": d.get("revenue", ""),
            "company_linkedin": social.get("linkedin", ""), "whatsapp": social.get("whatsapp", ""),
            "social": " ".join(v for k, v in social.items() if k not in ("linkedin", "whatsapp")),
            "registration": "; ".join(f"{k}: {v}" for k, v in (d.get("registration") or {}).items()),
            "technology": ", ".join(d.get("technology") or []), "mail_provider": d.get("mail_provider", ""),
            "careers_page": d.get("careers_page", ""), "contact_page": d.get("contact_page", ""),
            "all_phones": "; ".join(f"{p['number']} ({p['type']})" for p in phones),
            "mobile": "; ".join(p["number"] for p in phones if p["type"] == "Mobile"),
            "all_emails": "; ".join(f"{e['email']} ({e['department']})" for e in (d.get("emails") or []))}


def _row(r):
    r = dict(r)
    r.update(company_fields(r.pop("details", "")))
    return r


def company_rows(rows):
    return [_row(r) for r in rows]


def _shown_email(r):
    """(email that may be used, unconfirmed email, status label)."""
    e, b, v = r.get("email", ""), r.get("basis", ""), r.get("verify", "")
    if not e or v == "invalid":
        return "", "", ""
    if v == "valid":
        return e, "", VERIFIED
    if b in PUBLISHED:
        return e, "", "Published, catch-all domain" if v == "risky" else "Published online"
    return "", e, LABEL.get(v, "Not verified")


def decision_rows(rows):
    out = []
    for r in rows:
        r = _row(r)
        b = r.get("basis", "")
        shown, maybe, status = _shown_email(r)
        r["email"], r["guess_email"], r["email_status"] = shown, maybe, status if shown else ""
        inbox = _first(r.get("inboxes"))
        if shown:
            r["route"] = ROUTE.get(b, "Personal email (verified)")
        elif r.get("direct_phone"):
            r["route"] = "Direct phone"
        elif inbox:
            r["route"] = f"Company inbox: {inbox}"
        elif r.get("phone"):
            r["route"] = "Company phone"
        else:
            continue  # nothing usable to show (they appear in the Unconfirmed emails tab)
        out.append(r)
    return out


def guessed_rows(rows):
    out = []
    for r in rows:
        if r.get("basis") in UNCONFIRMED and r.get("email"):
            r = _row(r)
            v = r.get("verify", "")
            r["verify"] = v or "unchecked"
            r["verify_label"] = LABEL.get(v, "Not verified")
            r["how"] = HOW[r["basis"]] + (f" ({r['provider']})" if r.get("provider") else "")
            out.append(r)
    order = {"valid": 0, "risky": 1, "unknown": 2, "pending": 3, "unchecked": 3, "invalid": 4}
    out.sort(key=lambda r: (order.get(r["verify"], 3), r.get("tier", "")))
    return out


def guessed_summary(rows):
    s = {"valid": 0, "risky": 0, "invalid": 0, "unknown": 0, "not_verified": 0, "total": len(rows)}
    for r in rows:
        k = r["verify"]
        if k in ("valid", "risky", "invalid", "unknown"):
            s[k] += 1
        else:
            s["not_verified"] += 1
    return s


GROUP_ORDER = {"verified": 0, "route": 1, "guess": 2}
WEAK = ("not on a team page", "many founders", "same name on several companies")


def is_lead(r):
    """A real-looking person (not a client quote / placeholder / directory listing)."""
    return (r.get("name_conf") or 0) >= 45 and not any(w in (r.get("flags") or "") for w in WEAK)


def lead_rows(rows):
    """One list of EVERY lead, best first: published/verified email, then company route (inbox/phone), then unconfirmed."""
    out = []
    for r in rows:
        if not is_lead(r):
            continue
        r = _row(r)
        inbox = _first(r.get("inboxes"))
        shown, guess, status = _shown_email(r)
        has_route = bool(r.get("direct_phone") or inbox or r.get("phone"))
        if shown:
            r["group"], r["group_label"], r["email_status"] = "verified", "Verified / published email", status
        elif has_route:
            r["group"], r["group_label"] = "route", "Reachable by company inbox / phone"
            r["email_status"] = "Unconfirmed" if guess else ""
        elif guess:
            r["group"], r["group_label"], r["email_status"] = "guess", "Unconfirmed email only", status
        else:
            continue
        r["email"] = shown or guess  # a guess still counts as 'an email' for the Step 3 filter (it is labelled)
        r["inbox"] = inbox
        r["contact_best"] = shown or r.get("direct_phone") or inbox or r.get("phone") or guess
        out.append(r)
    out.sort(key=lambda r: (GROUP_ORDER[r["group"]], -(r.get("confidence") or 0)))
    return out


def lead_summary(rows):
    s = {"total": len(rows), "verified": 0, "route": 0, "guess": 0}
    for r in rows:
        s[r["group"]] += 1
    return s
