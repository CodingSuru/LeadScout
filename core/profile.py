# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import json, os, re

LIST_KEYS = ["target_roles", "keywords", "dorks", "dork_templates", "exclude_domains",
             "pitch_angles", "discovery_queries"]
GENERIC_ONE = {"research", "creative", "marketing", "enterprise", "professional", "services", "consulting",
               "technology", "digital", "engineering", "company", "business", "mid-market"}
STOPW = {"company", "firm", "agency", "and", "or", "with", "for", "of", "the", "a", "an"}


def load_prompt():
    with open(os.path.join(os.path.dirname(__file__), "prompt_template.txt"), encoding="utf-8") as f:
        return f.read()


DORK_KINDS = ("people", "emails", "contact", "team", "files")


def _lead_dorks(v):
    """The LLM's searches for leads: [{find, query}]. Unfilled templates and oversized text are dropped."""
    out = {}
    for x in v if isinstance(v, list) else []:
        if isinstance(x, str):
            x = {"query": x}
        if not isinstance(x, dict):
            continue
        q = " ".join(str(x.get("query") or "").split())
        if not q or len(q) > 300 or "{" in q:
            continue
        find = str(x.get("find") or "").lower()
        out.setdefault(q, "people" if "linkedin.com/in" in q.lower() else find if find in DORK_KINDS else "contact")
    return [{"find": f, "query": q} for q, f in list(out.items())[:30]]


def _int(v, default=0):
    try:
        return max(0, int(float(str(v).replace(",", ""))))
    except (TypeError, ValueError):
        return default


def _strs(v):
    return [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []


def _derive_core(industries):
    out = []
    for ind in industries:
        for part in re.split(r"\s+(?:and|or|with)\s+|,|/", ind.lower()):
            words = [w for w in re.findall(r"[a-z0-9\-\+]+", part) if w not in STOPW]
            if not words:
                continue
            if len(words) == 1 and (words[0] in GENERIC_ONE or len(words[0]) < 4 and words[0] != "it"):
                continue
            out.append(" ".join(words))
    return list(dict.fromkeys(out))


def _derive_size(sizes):
    lows, unbounded = [], False
    for s in sizes:
        nums = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", s)]
        if nums:
            lows.append(nums[0])
        if "+" in s:
            unbounded = True
    hi = 0 if unbounded else max([int(n.replace(",", "")) for s in sizes for n in re.findall(r"\d[\d,]*", s)] or [0])
    return (min(lows) if lows else 0), hi


def _seeds(v):
    """seed_companies: names (optionally with city / website) that are checked FIRST, before any generic search."""
    out = []
    for x in v if isinstance(v, list) else []:
        if isinstance(x, str):
            x = {"name": x}
        if not isinstance(x, dict) or not str(x.get("name", "")).strip():
            continue
        web = re.sub(r"^https?://(www\.)?", "", str(x.get("website") or "").strip().lower()).split("/")[0]
        out.append({"name": str(x["name"]).strip(), "city": str(x.get("city") or "").strip(), "website": web})
    return out


def parse(text):
    if not text or not text.strip():
        raise ValueError("The profile is empty.")
    t = re.sub(r"```(?:json)?", "", text)
    a, b = t.find("{"), t.rfind("}")
    if a == -1 or b == -1:
        raise ValueError("No JSON object found. Ask the LLM to return only the JSON block.")
    try:
        data = json.loads(t[a:b + 1])
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON from the LLM: {e}. Ask it to fix the JSON.")
    if not isinstance(data, dict):
        raise ValueError("The profile must be one JSON object { ... }.")
    tc = data.get("target_companies") if isinstance(data.get("target_companies"), dict) else {}
    p = {"product": data.get("product") if isinstance(data.get("product"), dict) else {},
         "industries": _strs(tc.get("industries")), "company_sizes": _strs(tc.get("company_sizes")),
         "countries": _strs(tc.get("countries")), "cities": _strs(tc.get("cities")),
         "default_phone_region": (str(data.get("default_phone_region") or "IN").upper()[:2] or "IN")}
    for k in LIST_KEYS:
        p[k] = _strs(data.get(k))
    cs = data.get("company_signals") if isinstance(data.get("company_signals"), dict) else {}
    p["core"] = [s.lower() for s in _strs(cs.get("core"))] or _derive_core(p["industries"])
    p["supporting"] = [s.lower() for s in _strs(cs.get("supporting"))] or [k.lower() for k in p["keywords"]]
    p["reject"] = [s.lower() for s in _strs(cs.get("reject"))]
    p["competitors"] = [s.lower() for s in _strs(cs.get("competitors"))]
    sr = data.get("size_range") or {}
    dmin, dmax = _derive_size(p["company_sizes"])
    sr = sr if isinstance(sr, dict) else {}
    p["size_min"] = _int(sr.get("min")) or dmin or 0
    p["size_max"] = _int(sr.get("max")) or dmax or 0
    p["seeds"] = _seeds(data.get("seed_companies"))
    p["lead_dorks"] = _lead_dorks(data.get("lead_dorks"))
    p["require_english"] = bool(data.get("require_english", False))
    if not p["target_roles"]:
        raise ValueError("'target_roles' is missing or empty.")
    if not (p["discovery_queries"] or p["industries"] or p["dorks"] or p["dork_templates"] or p["seeds"]):
        raise ValueError("Need 'discovery_queries' or 'industries' so the tool knows what to search.")
    if not p["core"]:
        raise ValueError("Need 'company_signals.core' (or 'industries') so the tool can qualify companies.")
    return p


LIST_DEFAULTS = ["industries", "company_sizes", "countries", "cities", "target_roles", "keywords", "dorks", "dork_templates",
                 "exclude_domains", "pitch_angles", "discovery_queries", "core", "supporting", "reject", "competitors"]


def normalize(p):
    """Bring ANY saved profile (from this or an older release, or even a damaged one) to the current complete shape,
    so code can rely on every key being present. Missing keys get safe defaults; nothing is ever lost."""
    src = p if isinstance(p, dict) else {}
    out = {"product": src.get("product") if isinstance(src.get("product"), dict) else {}}
    for k in LIST_DEFAULTS:
        out[k] = _strs(src.get(k))
    for k in ("core", "supporting", "reject", "competitors"):
        out[k] = [s.lower() for s in out[k]]
    if not out["core"]:
        out["core"] = _derive_core(out["industries"])
    out["default_phone_region"] = (str(src.get("default_phone_region") or "IN").upper()[:2] or "IN")
    out["size_min"], out["size_max"] = _int(src.get("size_min")), _int(src.get("size_max"))
    out["seeds"] = _seeds(src.get("seeds") if "seeds" in src else src.get("seed_companies"))
    out["require_english"] = bool(src.get("require_english", False))
    out["lead_dorks"] = _lead_dorks(src.get("lead_dorks"))
    return out


def summary(p):
    p = normalize(p)
    return {"product": (p.get("product") or {}).get("name", ""), "roles": len(p["target_roles"]),
            "industries": len(p["industries"]), "cities": len(p["cities"]),
            "core": len(p["core"]), "reject": len(p["reject"]), "competitors": len(p["competitors"]),
            "queries": len(p["discovery_queries"]), "dorks": len(p["dorks"]), "lead_dorks": len(p["lead_dorks"]),
            "size": f"{p['size_min']}-{p['size_max'] or 'any'}",
            "seeds": len(p["seeds"]), "require_english": p["require_english"],
            "derived_signals": not p["reject"],
            "pitch_angles": p["pitch_angles"]}
