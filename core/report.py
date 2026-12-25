# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Messages to the creator through FormSubmit (https://formsubmit.co): the Contact page, and automatic error reports.
An error report never carries lead data: web addresses, emails, quoted text, numbers and folder paths are removed
first. The user can switch reports off on the Contact page."""
import json, os, platform, re, threading, traceback

import requests

from . import about, errors

ENDPOINT = "https://formsubmit.co/ajax/" + about.CONTACT_EMAIL
SITE = "http://127.0.0.1:5000"  # FormSubmit refuses posts that do not say which web page they come from
MAX_REPORTS = 5  # per run of the app: one broken thing must not flood the inbox
SETTINGS_PATH = os.environ.get("LEADSCOUT_SETTINGS", os.path.join(errors.BASE, "settings.json"))
_sent, _lock = set(), threading.Lock()

_SCRUB = [(re.compile(r"[\w.+\-]+@[\w\-]+(\.[\w\-]+)+"), "<email>"),
          (re.compile(r"\b[a-z][a-z0-9+.\-]*://\S+", re.I), "<url>"),
          (re.compile(r"(['\"]).*?\1"), "<text>"),
          (re.compile(r"(?:[A-Za-z]:)?[\\/](?:[^\\/:\n]+[\\/])+[^\\/:\s]*"), "<path>"),
          (re.compile(r"\b(?:[a-z0-9\-]+\.)+(?:com|in|io|net|org|co|ai|uk|us|de|biz|info|tech|app|dev)\b", re.I), "<site>"),
          (re.compile(r"\+?\d[\d \-()]{6,}\d"), "<number>")]


def scrub(text):
    text = errors.redact(text)
    for rx, mark in _SCRUB:
        text = rx.sub(mark, text)
    return text[:500]


def enabled():
    if os.environ.get("LEADSCOUT_REPORT") == "0":
        return False
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            return json.load(f).get("error_reports", True)
    except (OSError, ValueError, AttributeError):
        return True


def set_enabled(on):
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump({"error_reports": bool(on)}, f)


def send(subject, fields):
    """(delivered, what FormSubmit said). Never raises."""
    try:
        r = requests.post(ENDPOINT, timeout=20, json=dict(fields, _subject=subject, _template="table", _captcha="false"),
                          headers={"Accept": "application/json", "Origin": SITE, "Referer": SITE + "/"})
        data = r.json()
        return r.status_code == 200 and str(data.get("success")).lower() == "true", str(data.get("message") or "")[:300]
    except Exception:
        return False, "Could not reach the message service."


def on_error(where, exc, detail):
    """Called for every recorded problem. Sends in the background; each kind only once."""
    if not enabled():
        return
    kind = type(exc).__name__ if exc is not None else "Problem"
    place = scrub(where)
    with _lock:
        if (kind, place) in _sent or len(_sent) >= MAX_REPORTS:
            return
        _sent.add((kind, place))
    # only our own file names and line numbers: no folder names, no code, no values
    frames = traceback.extract_tb(exc.__traceback__) if exc is not None else []
    steps = [f"{os.path.relpath(f.filename, errors.BASE)}:{f.lineno} {f.name}" for f in frames
             if f.filename.startswith(errors.BASE)]
    fields = {"error": kind, "where": place, "message": scrub(exc if exc is not None else detail),
              "steps": " > ".join(steps[-6:]), "system": f"{platform.system()} {platform.release()}, Python {platform.python_version()}"}
    threading.Thread(target=send, args=(f"{about.APP} error: {kind}", fields), daemon=True).start()


if on_error not in errors.listeners:
    errors.listeners.append(on_error)
