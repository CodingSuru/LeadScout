# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""On your own computer: sign in once with an account from the LeadScout website.

The website checks the email and password. Only the email is remembered here (account.json) - never the password -
and leads stay on this computer."""
import json, os

import requests

from . import errors

SITE = os.environ.get("LEADSCOUT_SIGNIN_URL", "https://leadscout-mt3x.onrender.com").strip().rstrip("/")
PATH = os.environ.get("LEADSCOUT_ACCOUNT", os.path.join(errors.BASE, "account.json"))


def email():
    try:
        with open(PATH, encoding="utf-8") as f:
            return str(json.load(f).get("email") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def needed():
    return bool(SITE) and not email()


def sign_in(address, password):
    """Returns "" on success, otherwise what to tell the person."""
    try:  # the free website sleeps when idle and takes about a minute to wake
        r = requests.post(SITE + "/api/auth/login", json={"email": address, "password": password}, timeout=100)
        answer = r.json()
    except (requests.RequestException, ValueError):
        return "The LeadScout website could not be reached. Check your internet, wait a minute and try again."
    if r.status_code != 200 or not answer.get("ok"):
        return str(answer.get("error") or "Sign-in failed.")[:200]
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump({"email": address}, f)
    return ""


def sign_out():
    if os.path.exists(PATH):
        os.remove(PATH)
