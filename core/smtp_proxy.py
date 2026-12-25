# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Verify a mailbox by talking to the mail server THROUGH a SOCKS5 proxy.
Use this when your own network blocks outbound port 25 but you have a proxy/tunnel on a network that allows it
(for example:  ssh -D 1080 you@your-server   then enter  socks5://127.0.0.1:1080 ).
The idea (SMTP over SOCKS) comes from the open-source verifiers reisepass/email-verifier, Reacher and AfterShip;
this is a small independent implementation that reuses LeadScout's own classification rules."""
import os, random, re, smtplib, socket, string
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import emails as em

SMTP_PORT = 25
HELO = os.environ.get("LEADSCOUT_HELO", "mail-check.local")
MAIL_FROM = os.environ.get("LEADSCOUT_MAIL_FROM", "verify@example.com")
_DISPOSABLE = None
_p25 = {}


def _disposable():
    global _DISPOSABLE
    if _DISPOSABLE is None:
        f = Path(__file__).resolve().parent.parent / "external" / "email_verifier" / "data" / "disposable_domains.txt"
        try:
            _DISPOSABLE = {l.strip().lower() for l in f.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")}
        except Exception:
            _DISPOSABLE = set()
    return _DISPOSABLE


def parse(proxy_url):
    """socks5://user:pass@host:1080  ->  dict, or None if it is not a usable proxy address."""
    u = urlparse((proxy_url or "").strip())
    if u.scheme not in ("socks5", "socks5h", "socks4", "socks4a") or not u.hostname or not u.port:
        return None
    return dict(kind="socks4" if u.scheme.startswith("socks4") else "socks5", host=u.hostname, port=u.port,
                user=unquote(u.username) if u.username else None, pw=unquote(u.password) if u.password else None)


class _SocksSMTP(smtplib.SMTP):
    def __init__(self, proxy, *a, **k):
        self._proxy = proxy
        super().__init__(*a, **k)

    def _get_socket(self, host, port, timeout):
        import socks
        s = socks.socksocket()
        s.set_proxy(socks.SOCKS5 if self._proxy["kind"] == "socks5" else socks.SOCKS4, self._proxy["host"], self._proxy["port"],
                    rdns=True, username=self._proxy["user"], password=self._proxy["pw"])
        s.settimeout(timeout)
        s.connect((host, port))
        return s


def port25_open(proxy_url):
    """Can the proxy reach a big mail server on port 25? (cached per proxy)"""
    if proxy_url not in _p25:
        p = parse(proxy_url)
        ok = False
        if p:
            try:
                s = _SocksSMTP(p, timeout=10)
                s.connect("gmail-smtp-in.l.google.com", SMTP_PORT)
                s.close()
                ok = True
            except Exception:
                ok = False
        _p25[proxy_url] = ok
    return _p25[proxy_url]


def reset():
    _p25.clear()


def check(email, proxy_url):
    """Returns (status, detail) using the same labels as core.verify."""
    from .verify import NOT_FOUND, POLICY
    p = parse(proxy_url)
    if not p:
        return "unchecked", "Proxy address is not valid (use socks5://host:port)"
    local, domain = email.split("@")
    if domain in _disposable():
        return "invalid", "Domain is disposable"
    hosts = em.mx_hosts(domain)
    if not hosts:
        return "invalid", "The domain has no mail server (no MX record)"
    last = "Could not connect to the mail server through the proxy"
    for host in hosts[:2]:
        try:
            s = _SocksSMTP(p, timeout=12)
            s.connect(host, SMTP_PORT)
            s.ehlo(HELO)
            code, msg = s.mail(MAIL_FROM)
            if code >= 400:
                s.close()
                return "unknown", f"Mail server refused the sender: {code} {msg.decode(errors='ignore')[:60]}"
            rc, rm = s.rcpt(email)
            rm = rm.decode(errors="ignore")
            if rc in (250, 251):
                bogus = "zq" + "".join(random.choices(string.ascii_lowercase + string.digits, k=12)) + "@" + domain
                s.rset()
                s.mail(MAIL_FROM)
                bc, _ = s.rcpt(bogus)
                s.close()
                if bc in (250, 251):
                    return "risky", "Domain accepts every address (catch-all), so this mailbox cannot be confirmed"
                return "valid", "Mail server accepted this mailbox"
            s.close()
            text = f"{rc} {rm}"
            if rc in (550, 551, 553) and NOT_FOUND.search(rm) and not POLICY.search(rm):
                return "invalid", text[:120]
            return "unknown", text[:120]
        except (smtplib.SMTPException, OSError, socket.timeout) as ex:
            last = f"Could not complete the check ({type(ex).__name__})"
            continue
    return "unknown", last
