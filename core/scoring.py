# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Seniority, department and a 0-100 confidence score for each contact."""
import re

from . import people as pp

SENIORITY = [("Owner / Founder", r"founder|owner|proprietor"),
             ("C-level", r"chief|\b(ceo|cto|coo|cio|cfo|cmo|cpo)\b|managing director|president(?!.*vice)"),
             ("VP", r"\bvp\b|vice president"), ("Director", r"director"), ("Head", r"\bhead\b"),
             ("Manager", r"manager|lead\b")]
DEPARTMENT = [("Engineering", r"engineer|technology|technical|\bcto\b"), ("Delivery / PMO", r"delivery|pmo|program|project"),
              ("Operations", r"operat|\bcoo\b"), ("IT", r"\bit\b|information|\bcio\b"),
              ("People / HR", r"people|\bhr\b|human"), ("Finance", r"financ|\bcfo\b"),
              ("Sales / Marketing", r"sales|market|business development|growth|\bcmo\b"),
              ("Leadership", r"founder|\bceo\b|chief executive|managing director|president|owner|general manager")]


def _first(table, role, default):
    return next((label for label, rx in table if re.search(rx, role, re.I)), default)


def seniority(role):
    return _first(SENIORITY, role, "Other")


def department(role):
    return _first(DEPARTMENT, role, "Other")


def confidence(person, verify_status=""):
    """How sure are we that this is a real person at this company AND that the email reaches them."""
    score = {"schema": 40, "team": 35, "provider": 35, "other": 10}.get(person.get("ctx"), 10)
    score += 10 if pp.name_known(person["name"]) else 0
    score += 5 if person.get("pages", 1) > 1 else 0
    score += {"found": 35, "role inbox": 30, "fuzzy": 20, "inferred": 10, "guessed": 0,
              "provider": 30 if person.get("verified") else 15}.get(person.get("basis"), 0)
    score += 10 if verify_status == "valid" else 0
    if person.get("capC"):
        score -= 30
    return max(0, min(100, score))
