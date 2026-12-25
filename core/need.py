# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""'What do you need to reach them?' filter + ordering.
need  : any | email | phone | both        (which contact type a row must have)
kinds : p, i or pi                        (p = personal email, i = company inbox like info@; used when counting 'email')
prio  : email | phone                      (which contact type is listed first)
Every column is still shown/exported; only the rows kept and their order change."""
import datetime



def parse(args):
    need = args.get("need", "any")
    kinds = "".join(k for k in args.get("kinds", "pi") if k in "pi") or "pi"
    prio = args.get("prio", "email")
    return (need if need in ("any", "email", "phone", "both") else "any"), kinds, (prio if prio in ("email", "phone") else "email")


def _flags(r, kinds, company):
    personal = False if company else bool(r.get("email"))
    inbox = bool(r.get("inboxes"))
    phone = bool(r.get("phone") or r.get("direct_phone"))
    email = (personal and "p" in kinds) or (inbox and "i" in kinds)
    return personal, inbox, phone, email


def _since(args):
    """(first day, last day) as 'YYYY-MM-DD' strings; empty means open-ended."""
    days = {"today": 0, "7": 6, "30": 29}.get(str(args.get("period") or ""))
    if days is not None:
        return (datetime.date.today() - datetime.timedelta(days=days)).isoformat(), ""
    if args.get("period") == "custom":
        return str(args.get("from") or "")[:10], str(args.get("to") or "")[:10]
    return "", ""


def when_where(rows, args):
    """Source ('auto' | 'api' | 'dork'), date found and free-text filters."""
    source, text = str(args.get("source") or ""), str(args.get("q") or "").strip().lower()
    first, last = _since(args)
    out = []
    for r in rows:
        day = str(r.get("found_at") or "")[:10]
        if source and (r.get("source") or "auto") != source:
            continue
        if (first and day < first) or (last and day > last):
            continue
        if text and not any(text in str(r.get(k) or "").lower()
                            for k in ("name", "role", "company", "email", "domain", "city", "country", "inboxes")):
            continue
        out.append(r)
    status = str(args.get("status_is") or "")
    if status == "due":
        out = [r for r in out if r.get("due")]
    elif status:
        out = [r for r in out if (r.get("lead_status") or "new") == status]
    if str(args.get("signals") or "") == "1":
        out = [r for r in out if r.get("signals")]
    return out


def apply(rows, args, company=False):
    need, kinds, prio = parse(args)
    try:
        minconf = int(args.get("minconf") or 0)
    except (TypeError, ValueError):
        minconf = 0
    only_confirmed = str(args.get("confirmed") or "") == "1"
    out = []
    for r in when_where(rows, args):
        if not company and minconf and (r.get("confidence") or 0) < minconf:
            continue
        if not company and only_confirmed and r.get("email_status") not in ("Verified \u2713", "Published online", "Approved by you"):
            continue
        personal, inbox, phone, email = _flags(r, kinds, company)
        if need == "email" and not email:
            continue
        if need == "phone" and not phone:
            continue
        if need == "both" and not (email and phone):
            continue
        r = dict(r, has_personal=personal, has_inbox=inbox, has_phone=phone)
        r["contact"] = " + ".join(x for x, ok in (("Personal email", personal), ("Company inbox", inbox), ("Phone", phone)) if ok) or "none"
        out.append(r)

    def score(r):
        if prio == "phone":
            return 3 * r["has_phone"] + 2 * r["has_personal"] + r["has_inbox"]
        return 3 * r["has_personal"] + 2 * r["has_inbox"] + r["has_phone"]
    out.sort(key=lambda r: (-score(r), r.get("tier", ""), -(r.get("fit") or 0)))
    return out


def counts(rows, company=False):
    c = dict(total=len(rows), personal=0, inbox=0, phone=0, email_any=0)
    for r in rows:
        p, i, ph, _ = _flags(r, "pi", company)
        c["personal"] += p
        c["inbox"] += i
        c["phone"] += ph
        c["email_any"] += (p or i)
    return c
