# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Create account: a 6 digit code (and link) is emailed to the person before the account is made.

The mail goes through a small Google Apps Script running in the owner's Gmail (mail/gmail-sender.gs). It is called
over HTTPS, because free hosts block the normal mail (SMTP) ports.
Waiting sign-ups are kept in memory only (never on disk, never in a cookie) and expire after 10 minutes."""
import hmac, os, secrets, threading, time

import requests

from . import errors

LIFETIME, TRIES, RESEND_WAIT, PER_EMAIL_HOUR, ALL_HOUR = 600, 5, 60, 5, 40
_pending = {}  # id -> {email, password, details, code, expires, tries}
_sent = []     # (time, email) of recent mails, so nobody can use this to flood an inbox
_lock = threading.Lock()


class SignupError(Exception):
    pass


def _deliver(to, subject, text):
    url, secret = os.environ.get("MAIL_WEBHOOK_URL", "").strip(), os.environ.get("MAIL_WEBHOOK_SECRET", "").strip()
    if not url or not secret:
        raise SignupError("Sending email is not set up yet. The owner needs to set MAIL_WEBHOOK_URL and MAIL_WEBHOOK_SECRET.")
    try:
        r = requests.post(url, json={"secret": secret, "to": to, "subject": subject, "text": text}, timeout=30)
        answer = r.json()
    except (requests.RequestException, ValueError) as e:
        errors.record("sending the sign-up code", e)
        raise SignupError("The email could not be sent. Please try again in a minute.")
    if not answer.get("ok"):
        errors.record("sending the sign-up code", detail=str(answer.get("error"))[:200])
        raise SignupError("The email could not be sent. Please try again later.")


def _send_code(pid, entry, site):
    now = time.time()
    with _lock:
        _sent[:] = [x for x in _sent if now - x[0] < 3600]
        mine = [t for t, e in _sent if e == entry["email"]]
        if mine and now - max(mine) < RESEND_WAIT:
            raise SignupError("A code was just sent. Wait a minute before asking for another.")
        if len(mine) >= PER_EMAIL_HOUR or len(_sent) >= ALL_HOUR:
            raise SignupError("Too many codes were requested. Try again in an hour.")
        _sent.append((now, entry["email"]))
    entry.update(code=f"{secrets.randbelow(10 ** 6):06d}", expires=now + LIFETIME, tries=0)
    try:
        _deliver(entry["email"], f"{entry['code']} is your LeadScout code",
                 f"Hello {entry['details']['name']},\n\n"
                 f"Your LeadScout code is: {entry['code']}\n\n"
                 f"Or open this link and press Confirm:\n{site}/login#verify={pid}.{entry['code']}\n\n"
                 "The code works for 10 minutes. If you did not ask for it, ignore this email.\n")
    except SignupError:
        with _lock:  # a mail that never left does not count against the limits
            _sent.remove((now, entry["email"]))
        raise


def start(email, password, details, site):
    """Email a code and return the id of the waiting sign-up."""
    pid = secrets.token_urlsafe(18)
    entry = {"email": email, "password": password, "details": details}
    _send_code(pid, entry, site)
    with _lock:
        for old in [k for k, v in _pending.items() if v["expires"] < time.time() or v["email"] == email]:
            del _pending[old]
        _pending[pid] = entry
    return pid


def resend(pid, site):
    entry = _pending.get(pid)
    if not entry:
        raise SignupError("This sign-up has expired. Fill in the form again.")
    _send_code(pid, entry, site)


def check(pid, code):
    """Return (email, password, details) for the right code; each sign-up can be used once."""
    with _lock:
        entry = _pending.get(pid)
        if not entry or entry["expires"] < time.time():
            _pending.pop(pid, None)
            raise SignupError("This code has expired. Fill in the form again.")
        if not hmac.compare_digest(entry["code"].encode(), str(code).strip().encode()):
            entry["tries"] += 1
            if entry["tries"] >= TRIES:
                del _pending[pid]
                raise SignupError("Too many wrong codes. Fill in the form again.")
            raise SignupError("That code is not right.")
        del _pending[pid]
    return entry["email"], entry["password"], entry["details"]
