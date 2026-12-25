# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Setup check: shows which optional parts are installed, so nothing fails silently."""
import importlib, threading

from . import db, emails as em, errors, verify

_port = {"state": "checking", "ok": None}


def _run():
    _port.update(ok=em.port25_open(), state="done")


def start_background():
    threading.Thread(target=_run, daemon=True).start()


def recheck_port():
    em.reset_port25()
    _port.update(state="checking", ok=None)
    start_background()


def _has(mod):
    try:
        importlib.import_module(mod)
        return True
    except Exception:
        return False


def report():
    items = []

    def add(label, ok, impact, fix, optional=False):
        items.append(dict(label=label, ok=ok, impact=impact, fix=fix, optional=optional))
    ok_db, msg = db.check()
    add("Database (leads.db)", ok_db, f"Results cannot be saved or opened ({msg})",
        "Close other LeadScout windows/programs using leads.db, or move leads.db aside and restart")
    n = errors.count()
    if n:
        add(f"Recent problems recorded: {n}", False, "Some steps failed and were skipped; the app kept running. Open the details below or leadscout.log",
            "Click 'Show problems' on the page, or open leadscout.log", optional=True)
    add("Name quality filter (wordfreq)", _has("wordfreq"),
        "Fake names like 'Spotlight Card' or 'ERP Strategy' can slip into the results", "pip install wordfreq")
    add("First-name dictionary (gender-guesser)", _has("gender_guesser"),
        "People are scored with a little less confidence", "pip install gender-guesser (GPLv3 licence)", optional=True)
    eng = all(_has(m) for m in ("aiodns", "aiosmtplib", "email_validator", "backoff")) and verify.available()
    add("Email verifier engine", eng, "Guessed emails cannot be verified" + (f" ({verify.error()})" if verify.error() else ""),
        "pip install aiodns aiosmtplib email-validator backoff")
    if _port["state"] == "checking":
        items.append(dict(label="Free email checking is off on this network", ok=None, impact="Checking...", fix="", optional=True))
    else:
        add("Free email checking is off on this network", bool(_port["ok"]),
            "This is about your computer's internet connection, not your leads. Searching still works; only the free email check is off, so some emails stay unverified",
            "Nothing is required. To check emails, enter a Hunter key on the API search page, then press Verify emails under Results. Or try a different internet connection", optional=True)
    add("SOCKS5 proxy support (PySocks)", _has("socks"), "Verification through a SOCKS5 proxy is unavailable", "pip install PySocks", optional=True)
    add("Image reader (rapidocr)", _has("rapidocr_onnxruntime"), "Emails/phones shown as pictures cannot be read",
        "pip install rapidocr-onnxruntime pillow", optional=True)
    add("Browser renderer (playwright)", _has("playwright"), "JavaScript-heavy sites cannot be opened as a last resort",
        "pip install playwright  then  playwright install chromium", optional=True)
    return dict(items=items, problems=sum(1 for i in items if i["ok"] is False and not i["optional"]))
