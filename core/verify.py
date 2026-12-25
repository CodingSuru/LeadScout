# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Email verification using the open-source koprjaa/email-verifier engine (MIT, vendored in external/).
Result per email: status in valid | risky | invalid | unknown | unchecked, plus a plain-language detail.
  valid     mail server accepted this exact mailbox (and the domain is not catch-all)
  risky     domain is catch-all: it accepts every address, so this mailbox cannot be confirmed
  invalid   bad syntax, disposable domain, no mail server, or the server said the mailbox does not exist
  unknown   server unreachable / greylisted / inconclusive (retry later; never treat as valid)
  unchecked verification could not be attempted (e.g. this network blocks outbound port 25)"""
import asyncio, logging, os, random, re, sys, threading, time

import requests
from pathlib import Path

from . import emails as em

EXT = Path(__file__).resolve().parent.parent / "external" / "email_verifier"
INVALID_CODES = {"invalid_mailbox", "syntax_error", "disposable_domain", "no_mx_records"}
_engine = None
_engine_lock = threading.Lock()
_error = ""


NOT_FOUND = re.compile(r"5\.1\.1|5\.1\.10|user unknown|unknown user|no such (user|mailbox|recipient|person)|does not exist|"
                       r"doesn'?t exist|mailbox (unavailable|not found|unknown|does not)|recipient (address )?(rejected|unknown)|"
                       r"invalid (recipient|mailbox)|not a valid mailbox|address rejected|account .{0,30}(disabled|not found)", re.I)
POLICY = re.compile(r"5\.7\.|block|black ?list|spam|policy|reputation|denied|relay|not allowed|banned|rbl|spamhaus|sender", re.I)
FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com"}
_catch = {}


def classify(res):
    """Turn the engine's result dict into (status, detail)."""
    code = (res.get("status_code") or "")
    msg = res.get("message") or code
    if code == "unknown_smtp_error" and res.get("smtp_code_internal") in (550, 551):
        # the mail library raises on a 550 refusal, and the engine files that under 'unknown_smtp_error'
        if NOT_FOUND.search(msg) and not POLICY.search(msg):
            return "invalid", msg
    if res.get("is_valid") is True:
        if res.get("is_catchall"):
            return "risky", "Domain accepts every address (catch-all), so this mailbox cannot be confirmed"
        return "valid", "Mail server accepted this mailbox"
    if code in INVALID_CODES:
        return "invalid", msg
    return "unknown", msg or "Inconclusive"


class _Engine:
    def __init__(self):
        sys.path.insert(0, str(EXT))
        from verifier import EmailVerifier  # vendored upstream package
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        quiet = logging.getLogger("leadscout.verifier")
        quiet.setLevel(logging.ERROR)
        fut = asyncio.run_coroutine_threadsafe(self._make(EmailVerifier, quiet), self.loop)
        self.v = fut.result(timeout=30)

    async def _make(self, cls, logger):
        return cls(timeout=40, smtp_timeout=10, dns_timeout=5, catchall_test_enabled=True,
                   check_disposable_enabled=True, rate_limit_delay_base=1.5, max_concurrent_domains=3,
                   retry_attempts=1, retry_delay_base=4.0,
                   disposable_domains_file=str(EXT / "data" / "disposable_domains.txt"), logger=logger)

    def check(self, email, timeout=120):
        fut = asyncio.run_coroutine_threadsafe(self.v.verify_single_email(email), self.loop)
        return fut.result(timeout=timeout)


def engine():
    global _engine, _error
    with _engine_lock:
        if _engine is None and not _error:
            try:
                _engine = _Engine()
            except Exception as ex:  # missing deps etc.
                _error = f"{type(ex).__name__}: {ex}"
        return _engine


def available():
    return engine() is not None


def error():
    return _error


HUNTER_URL = "https://api.hunter.io/v2/email-verifier"
_hunter = {"dead": ""}


def reset_hunter():
    _hunter["dead"] = ""


def route(hunter_key="", proxy=""):
    """local   = open-source engine asks the mail server directly (needs port 25 on this network)
    proxy   = same question asked through your SOCKS5 proxy/tunnel (the proxy's network needs port 25)
    hunter  = Hunter API over HTTPS (limited free quota)
    None    = cannot verify"""
    if em.port25_open() and available():
        return "local"
    if (proxy or "").strip():
        from . import smtp_proxy
        if smtp_proxy.port25_open(proxy.strip()):
            return "proxy"
    return "hunter" if (hunter_key or "").strip() else None


def check_hunter(email, key):
    """Hunter's email-verifier endpoint (HTTPS, works when port 25 is blocked). Free plan is limited per month."""
    if _hunter["dead"]:
        return "unchecked", _hunter["dead"]
    r = None
    for _ in range(4):
        try:
            r = requests.get(HUNTER_URL, params={"email": email, "api_key": key.strip()}, timeout=30)
        except requests.RequestException:
            return "unknown", "Could not reach Hunter (network error)"
        if r.status_code == 202:  # Hunter is still verifying
            time.sleep(3)
            continue
        if r.status_code == 429 and not re.search(r"usage|quota|plan|credit|month", r.text, re.I):
            time.sleep(2)  # per-second rate limit, not the monthly quota
            continue
        break
    if r is None or r.status_code == 202:
        return "unknown", "Hunter was still verifying this address; try again later"
    if r.status_code in (401, 403):
        _hunter["dead"] = "Hunter API key was rejected"
        return "unchecked", _hunter["dead"]
    if r.status_code in (402, 429):
        _hunter["dead"] = "Hunter limit reached (monthly verification quota)"
        return "unchecked", _hunter["dead"]
    if r.status_code != 200:
        return "unknown", f"Hunter returned HTTP {r.status_code}"
    try:
        d = (r.json().get("data") or {})
    except ValueError:
        return "unknown", "Hunter returned an unreadable answer"
    st = str(d.get("status", "")).lower()
    if st == "valid":
        if d.get("accept_all"):
            return "risky", "Domain accepts every address (accept-all), so this mailbox cannot be confirmed"
        return "valid", "Hunter confirmed this mailbox"
    if st == "accept_all":
        return "risky", "Domain accepts every address (accept-all), so this mailbox cannot be confirmed"
    if st in ("invalid", "disposable"):
        return "invalid", f"Hunter says: {st}"
    return "unknown", f"Hunter says: {st or 'inconclusive'}"


def check(email, hunter_key="", proxy=""):
    """Never raises. Returns (status, detail)."""
    ce = em.clean_email(email)
    if not ce:
        return "invalid", "Not a valid email address"
    if not em.mx_ok(ce.split("@")[1]):
        return "invalid", "The domain has no mail server (no MX record)"
    r = route(hunter_key, proxy)
    if r == "proxy":
        from . import smtp_proxy
        return smtp_proxy.check(ce, proxy.strip())
    if r == "hunter":
        return check_hunter(ce, hunter_key)
    if r is None:
        return "unchecked", ("Outbound port 25 is blocked on this network and no Hunter API key was given" if not em.port25_open()
                             else f"Verifier engine not available ({_error})")
    eng = engine()
    try:
        status, detail = classify(eng.check(ce))
        if status == "valid" and ce.split("@")[1] not in FREEMAIL and _is_catchall(eng, ce.split("@")[1]):
            return "risky", "Domain accepts every address (catch-all), so this mailbox cannot be confirmed"
        return status, detail
    except Exception as ex:
        return "unknown", f"Verification error: {type(ex).__name__}"


def _is_catchall(eng, domain):
    """Independent guard: if a random made-up address is accepted too, the domain accepts everything.
    (The engine's own probe silently counts a failed probe as 'not catch-all'.)"""
    if domain not in _catch:
        try:
            r = eng.check(f"zq{random.randint(10**8, 10**9)}x@{domain}")
            _catch[domain] = classify(r)[0] in ("valid", "risky")
        except Exception:
            _catch[domain] = True  # cannot tell -> be cautious
    return _catch[domain]
