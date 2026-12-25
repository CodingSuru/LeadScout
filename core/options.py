# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Turns whatever the page (or a script) sends as run options into safe, complete settings.
Wrong types, missing values, negative numbers and absurd sizes are replaced by sensible values instead of crashing."""

import os

ENGINES = {"duckduckgo", "yahoo", "brave", "mojeek", "startpage", "google"}
NUM = {  # key: (default, low, high, kind)
    "target_leads": (0, 0, 5000, int), "max_queries": (150, 1, 500, int), "results_per_query": (10, 1, 30, int),
    "min_fit": (45, 0, 100, int), "max_pages": (6, 2, 15, int), "workers": (3, 1, 8, int), "delay": (3.0, 0.0, 120.0, float),
    "max_verify": (150, 0, 2000, int), "api_verify_cap": (40, 0, 500, int), "deep_max_calls": (6, 1, 20, int),
    "provider_cap": (25, 0, 2000, int),
}
BOOL = {"include_guessed": False, "enrich": True, "deep_email_search": True, "verify": True, "mine_directories": True,
        "ocr": True, "render": False}


def _num(v, default, lo, hi, kind):
    try:
        x = kind(float(v))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _bool(v, default):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str) and v.strip().lower() in ("true", "1", "yes", "on"):
        return True
    if isinstance(v, str) and v.strip().lower() in ("false", "0", "no", "off", ""):
        return False
    return default


def _engines(v, default):
    items = [e for e in str(v or "").replace(" ", "").lower().split(",") if e in ENGINES]
    return ",".join(dict.fromkeys(items)) or default


def clean(raw):
    raw = raw if isinstance(raw, dict) else {}
    o = {k: _num(raw.get(k), *spec[:3], spec[3]) if k in raw else spec[0] for k, spec in NUM.items()}
    for k, d in BOOL.items():
        o[k] = _bool(raw.get(k), d) if k in raw else d
    o["discovery_engines"] = _engines(raw.get("discovery_engines"), "duckduckgo,yahoo,brave,mojeek")
    o["email_engines"] = _engines(raw.get("email_engines"), "duckduckgo,yahoo,brave,mojeek")
    url = str(raw.get("searx_url") or "").strip()
    o["searx_url"] = url if url.lower().startswith(("http://", "https://")) else ""
    for k in ("hunter_key", "brave_key", "places_key", "apollo_key", "prospeo_key", "zerobounce_key", "millionverifier_key"):
        o[k] = str(raw.get(k) or "").strip()[:200]
    reacher = str(raw.get("reacher_url") or "").strip()
    o["reacher_url"] = reacher if reacher.lower().startswith(("http://", "https://")) else ""
    px = str(raw.get("socks_proxy") or "").strip()
    o["socks_proxy"] = px if px.lower().startswith(("socks5://", "socks5h://", "socks4://", "socks4a://")) else ""
    need = str(raw.get("need") or "any").lower()
    o["need"] = need if need in ("any", "email", "phone", "both") else "any"
    kinds = "".join(k for k in str(raw.get("kinds") or "pi").lower() if k in "pi")
    o["kinds"] = kinds or "pi"
    prio = str(raw.get("prio") or "email").lower()
    o["prio"] = prio if prio in ("email", "phone") else "email"
    if os.environ.get("SUPABASE_URL"):  # online: a user must not point the server at addresses of their choosing
        o.update(searx_url="", reacher_url="", socks_proxy="", render=False)
    return o
