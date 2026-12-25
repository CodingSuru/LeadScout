# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Bring your own API keys. Every provider is optional and off until you paste its key (or URL for Reacher).

  search      Brave Search, Google Places (also gives address and phone)
  people      Hunter, Apollo, Prospeo
  company     Apollo
  verify      Reacher (self-hosted, open source), ZeroBounce, MillionVerifier, Hunter

Rules: each provider has its own call limit per run so your credits cannot be drained; a rejected key or an
empty quota switches that provider off for the run; keys are never written to the database or the log.
Request formats follow the providers' public documentation as read in December 2026."""
import re, threading, time

import requests

from . import errors

KEYS = ("brave_key", "places_key", "hunter_key", "apollo_key", "prospeo_key", "zerobounce_key",
        "millionverifier_key", "reacher_url")
NAMES = {"brave_key": "Brave Search", "places_key": "Google Places", "hunter_key": "Hunter", "apollo_key": "Apollo",
         "prospeo_key": "Prospeo", "zerobounce_key": "ZeroBounce", "millionverifier_key": "MillionVerifier",
         "reacher_url": "Reacher"}
VERIFY_ORDER = ("reacher_url", "zerobounce_key", "millionverifier_key")


class Providers:
    def __init__(self, opts=None, log=None):
        opts = opts or {}
        self.key = {k: str(opts.get(k) or "").strip() for k in KEYS}
        self.cap = int(opts.get("provider_cap", 25))
        self.verify_cap = int(opts.get("api_verify_cap", 40))
        self.used = {k: 0 for k in KEYS}
        self.dead = {}
        self.log = log or (lambda m: None)
        self._lock = threading.Lock()

    def has(self, k):
        return bool(self.key.get(k)) and k not in self.dead

    def active(self):
        return [NAMES[k] for k in KEYS if self.key[k]]

    def _take(self, k, cap):
        with self._lock:
            if not self.has(k) or self.used[k] >= cap:
                return False
            self.used[k] += 1
            return True

    def _off(self, k, why):
        if k not in self.dead:
            self.dead[k] = why
            self.log(f"  ⚠ {NAMES[k]} switched off for this run: {why}")

    def _call(self, k, method, url, cap=None, **kw):
        """One capped, fail-safe request. Returns parsed JSON or None."""
        if not self._take(k, self.cap if cap is None else cap):
            return None
        kw.setdefault("timeout", 40)
        try:
            for attempt in range(3):
                r = requests.request(method, url, **kw)
                if r.status_code == 429 and attempt < 2:
                    time.sleep(2 * (attempt + 1))
                    continue
                break
            if r.status_code in (401, 403):
                self._off(k, "the key was rejected")
                return None
            if r.status_code in (402, 429):
                self._off(k, "quota or credit limit reached")
                return None
            if r.status_code in (202, 222):
                return None
            data = r.json()
            if r.status_code >= 400:
                code = str(data.get("error_code", "")) if isinstance(data, dict) else ""
                if code in ("INVALID_API_KEY", "INSUFFICIENT_CREDITS"):
                    self._off(k, code.replace("_", " ").lower())
                elif code != "NO_MATCH":
                    errors.record(f"{NAMES[k]} request", detail=f"HTTP {r.status_code} {code}")
                return None
            return data if isinstance(data, dict) else None
        except Exception as e:
            errors.record(f"{NAMES[k]} request", e)
            return None

    # ---------------- discovery ----------------
    def brave_search(self, q, n=10, max_calls=500):
        return [r["url"] for r in self.brave_results(q, n, max_calls)]

    def brave_results(self, q, n=10, max_calls=500):
        """[{url,title,body}]"""
        data = self._call("brave_key", "GET", "https://api.search.brave.com/res/v1/web/search", cap=max_calls,
                          headers={"X-Subscription-Token": self.key["brave_key"], "Accept": "application/json"},
                          params={"q": q, "count": min(20, n)})
        rows = ((data or {}).get("web") or {}).get("results") or []
        return [{"url": r["url"], "title": r.get("title", ""), "body": r.get("description", "")} for r in rows if r.get("url")]

    def places(self, q, region="IN"):
        """[{'website', 'extra': details}] for a text query such as 'software company Pune'."""
        fields = ("displayName", "formattedAddress", "addressComponents", "internationalPhoneNumber", "websiteUri")
        data = self._call("places_key", "POST", "https://places.googleapis.com/v1/places:searchText",
                          headers={"X-Goog-Api-Key": self.key["places_key"],
                                   "X-Goog-FieldMask": ",".join("places." + f for f in fields)},
                          json={"textQuery": q, "regionCode": region, "pageSize": 20})
        out = []
        for p in (data or {}).get("places") or []:
            if not p.get("websiteUri"):
                continue
            part = {}
            for c in p.get("addressComponents") or []:
                for t in c.get("types") or []:
                    part[t] = c.get("longText") or ""
            full = p.get("formattedAddress") or ""
            addr = {"street": "", "city": part.get("locality", ""), "state": part.get("administrative_area_level_1", ""),
                    "postal_code": part.get("postal_code", ""), "country": part.get("country", ""), "full": full}
            out.append({"website": p["websiteUri"], "extra": {"addresses": [addr] if full else [],
                        "places_phone": p.get("internationalPhoneNumber") or "",
                        "name": (p.get("displayName") or {}).get("text", "")}})
        return out

    # ---------------- company & people ----------------
    def company(self, domain):
        data = self._call("apollo_key", "GET", "https://api.apollo.io/api/v1/organizations/enrich",
                          headers={"x-api-key": self.key["apollo_key"]}, params={"domain": domain})
        o = (data or {}).get("organization") or {}
        if not o:
            return {}
        city, state, country = o.get("city") or "", o.get("state") or "", o.get("country") or ""
        full = ", ".join(x for x in (city, state, country) if x)
        return {"industry": o.get("industry") or "", "employees": str(o.get("estimated_num_employees") or ""),
                "founded": str(o.get("founded_year") or ""), "revenue": o.get("annual_revenue_printed") or "",
                "social": {"linkedin": o["linkedin_url"]} if o.get("linkedin_url") else {},
                "technology": list(o.get("technology_names") or [])[:15], "places_phone": o.get("phone") or "",
                "addresses": [{"street": "", "city": city, "state": state, "postal_code": "", "country": country,
                               "full": full}] if full else []}

    def people(self, domain, roles, limit=5):
        """Decision makers from Hunter and Apollo: [{name, role, email, verified, linkedin, phone, provider}]."""
        out = []
        data = self._call("hunter_key", "GET", "https://api.hunter.io/v2/domain-search",
                          headers={"X-API-KEY": self.key["hunter_key"]}, params={"domain": domain, "limit": 10, "type": "personal"})
        for e in (((data or {}).get("data") or {}).get("emails") or []):
            name = f"{e.get('first_name') or ''} {e.get('last_name') or ''}".strip()
            title = e.get("position") or ""
            if name and e.get("value") and _role_match(title, roles):
                out.append(dict(name=name, role=title, email=e["value"], linkedin=e.get("linkedin") or "",
                                phone=e.get("phone_number") or "", provider="Hunter",
                                verified=(e.get("verification") or {}).get("status") == "valid"))
        if len(out) < limit and self.has("apollo_key"):
            out += self._apollo_people(domain, roles, limit - len(out))
        return out[:limit]

    def _apollo_people(self, domain, roles, limit):
        head = {"x-api-key": self.key["apollo_key"]}
        # the search costs no credits and returns no emails; each 'match' afterwards does cost credits
        data = self._call("apollo_key", "POST", "https://api.apollo.io/api/v1/mixed_people/api_search", cap=self.cap * 3,
                          headers=head, params=[("q_organization_domains_list[]", domain), ("per_page", limit)]
                          + [("person_titles[]", r) for r in roles[:12]])
        out = []
        for p in ((data or {}).get("people") or [])[:limit]:
            m = self._call("apollo_key", "POST", "https://api.apollo.io/api/v1/people/match", cap=self.cap * 3,
                           headers=head, params={"id": p.get("id")})
            x = (m or {}).get("person") or {}
            if x.get("name"):
                out.append(dict(name=x["name"], role=x.get("title") or "", email=x.get("email") or "",
                                linkedin=x.get("linkedin_url") or "", phone="", provider="Apollo",
                                verified=x.get("email_status") == "verified"))
        return out

    def find_email(self, name, domain):
        """(email, verified, provider) for one person who has none, or None."""
        data = self._call("prospeo_key", "POST", "https://api.prospeo.io/enrich-person",
                          headers={"X-KEY": self.key["prospeo_key"], "Content-Type": "application/json"},
                          json={"data": {"full_name": name, "company_website": domain}})
        e = (((data or {}).get("person") or {}).get("email")) or {}
        addr = e.get("email") or ""
        if "@" in addr and "*" not in addr:
            return addr, str(e.get("status", "")).upper() == "VERIFIED", "Prospeo"
        return None

    # ---------------- verification ----------------
    def verifier(self):
        """The paid/self-hosted verifier to use first, or None."""
        return next((k for k in VERIFY_ORDER if self.has(k) and self.used[k] < self.verify_cap), None)

    def verify(self, email):
        """(status, detail) with LeadScout's labels, or None when no provider could answer."""
        k = self.verifier()
        if not k:
            return None
        if k == "reacher_url":
            data = self._call(k, "POST", self.key[k].rstrip("/") + "/v0/check_email", cap=self.verify_cap,
                              json={"to_email": email}, timeout=90)
            st = str((data or {}).get("is_reachable") or "")
            label = {"safe": "valid", "risky": "risky", "invalid": "invalid", "unknown": "unknown"}.get(st)
        elif k == "zerobounce_key":
            data = self._call(k, "POST", "https://api.zerobounce.net/v2/validate", cap=self.verify_cap,
                              data={"api_key": self.key[k], "email": email})
            st = str((data or {}).get("status") or "").lower()
            label = {"valid": "valid", "invalid": "invalid", "catch-all": "risky", "unknown": "unknown",
                     "spamtrap": "invalid", "abuse": "risky", "do_not_mail": "risky"}.get(st)
        else:
            data = self._call(k, "GET", "https://api.millionverifier.com/api/v3/", cap=self.verify_cap,
                              params={"api": self.key[k], "email": email, "timeout": 20})
            st = str((data or {}).get("result") or "").lower()
            label = {"ok": "valid", "catch_all": "risky", "unknown": "unknown", "invalid": "invalid",
                     "disposable": "invalid"}.get(st)
        return (label, f"{NAMES[k]}: {st}") if label else None


def _role_match(title, roles):
    t = title.lower()
    return any(re.search(rf"(?<![a-z]){re.escape(r.lower())}(?![a-z])", t) for r in roles)
