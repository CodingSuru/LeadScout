# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
import csv, io
from urllib.parse import quote_plus

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from . import about

# (header, key, width)
PERSON = [("Name", "name", 24), ("Role", "role", 22), ("Seniority", "seniority", 16), ("Department", "department", 18),
          ("Email", "email", 34), ("Email status", "email_status", 24), ("Confidence", "confidence", 11),
          ("Direct phone", "direct_phone", 20), ("Person LinkedIn", "linkedin", 34), ("Tier", "tier", 6)]
COMPANY = [("Company", "company", 28), ("Website", "domain", 24), ("Industry", "industry", 20), ("Employees", "employees", 18),
           ("Founded", "founded", 9), ("City", "city", 16), ("State", "state", 16), ("Country", "country", 14),
           ("Postal code", "postal_code", 12), ("Address", "address", 60), ("Company phone", "phone", 28),
           ("All phones (type)", "all_phones", 44), ("Mobile", "mobile", 22), ("WhatsApp", "whatsapp", 30),
           ("Company inbox", "inboxes", 34), ("Emails by department", "all_emails", 60),
           ("Company LinkedIn", "company_linkedin", 36), ("Other social", "social", 40), ("Technology", "technology", 30),
           ("Mail provider", "mail_provider", 18), ("Registration", "registration", 30), ("Legal name", "legal_name", 28),
           ("Revenue", "revenue", 12), ("Other locations", "other_locations", 40), ("Careers page", "careers_page", 30),
           ("Contact page", "contact_page", 30), ("Description", "description", 60), ("Fit", "fit", 6),
           ("Version", "version", 8)]
TRACE = [("Find person", "find", 30), ("Flags", "flags", 30), ("Source URL", "source_url", 44)]
WHEN = [("Source", "source", 8), ("Found on", "found_at", 20)]
TRACKING = [("Status", "lead_status", 12), ("Follow up", "follow_up", 14), ("Note", "note", 40),
            ("Buying signals", "signal_text", 60), ("Signal proof", "signal_link", 40)]
CONTACTS = [("Group", "group_label", 34)] + PERSON + [("Best contact", "contact_best", 34)] + COMPANY + TRACE + WHEN + TRACKING


def _find(p):
    return "https://www.google.com/search?q=" + quote_plus(f'"{p.get("name", "")}" "{p.get("company", "")}" linkedin')


def _value(row, key):
    if key == "find":
        return _find(row)
    v = row.get(key, "")
    if isinstance(v, str):
        v = ILLEGAL_CHARACTERS_RE.sub("", v)[:32000]
    return "" if v is None else v


def _sheet(wb, title, columns, rows):
    ws = wb.create_sheet(title)
    ws.append([c[0] for c in columns])
    for r in rows:
        ws.append([_value(r, c[1]) for c in columns])
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str):
                c.data_type = "s"  # text scraped from websites must never run as a formula
            c.font = Font(name="Arial", size=10)
    for c in ws[1]:
        c.font = Font(name="Arial", bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="000000")
    for i, col in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(i)].width = col[2]
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions


def _company_view(c):
    return dict(c, company=c.get("name", ""))


def to_xlsx(people, companies, rejected, selection=None, guessed=None, leads=None):
    wb = Workbook()
    wb.remove(wb.active)
    if leads is not None:
        _sheet(wb, "All leads", CONTACTS, leads)
    _sheet(wb, "Companies", COMPANY + WHEN + TRACKING[3:], [_company_view(c) for c in companies])
    _sheet(wb, "Decision makers", [("Best route", "route", 34)] + PERSON + COMPANY + TRACE, people)
    _sheet(wb, "Unconfirmed emails", [("Verified?", "verify_label", 18), ("Verification detail", "verify_detail", 50),
                                      ("Verified on", "verified_at", 18), ("Guessed email", "email", 34),
                                      ("Where it came from", "how", 48), ("Name", "name", 24), ("Role", "role", 22),
                                      ("Company", "company", 26), ("Website", "domain", 22)] + TRACE, guessed or [])
    _sheet(wb, "Rejected (review)", [("Version", "version", 8), ("Company", "name", 28), ("Website", "domain", 28),
                                     ("Fit", "fit", 7), ("Reason", "reasons", 80)], rejected)
    ws = wb.create_sheet("How to read")
    for line in [
        "All leads: every real-looking decision maker we can reach, best first: (1) verified or published email, (2) company inbox or phone, (3) only an unconfirmed email.",
        "Companies: one row per qualified company with location, phones, emails, social profiles and other facts the company publishes.",
        "Verified = a mail server or your verification provider accepted that mailbox. Published online = seen in public, not mailbox-tested.",
        "Unconfirmed emails: guesses and unverified provider addresses. Do not bulk-send to them; bounces damage your sending domain.",
        "Confidence (0-100) combines how sure we are about the person and about the address. No score guarantees delivery.",
        "Addresses that failed verification are never offered as a contact route.",
        "Before you contact anyone: include an opt-out, keep your do-not-contact list up to date, and follow DPDP, GDPR or CAN-SPAM as they apply."]:
        ws.append([line])
    if selection:
        n, kinds, prio = selection
        label = {"any": "everything (no contact filter)", "email": "rows that have an email", "phone": "rows that have a phone",
                 "both": "rows that have BOTH an email and a phone"}[n]
        ws.append([f"Your selection when this file was made: {label}; listed {prio}-first."])
    ws.append([f"Made with {about.CREDIT}. {about.COPYRIGHT}"])
    ws.column_dimensions["A"].width = 150
    wb.properties.creator = about.CREDIT
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def to_csv(leads, columns=None):
    """One flat file for CRM import."""
    def safe(v):
        s = str(v)
        if s[:1] in ("=", "@", "\t", "\r") or (s[:1] in ("+", "-") and not s[1:2].isdigit()):
            return "'" + s
        return s
    out = io.StringIO()
    w = csv.writer(out)
    columns = columns or CONTACTS
    w.writerow([c[0] for c in columns])
    for r in leads:
        w.writerow([safe(_value(r, c[1])) for c in columns])
    return io.BytesIO(out.getvalue().encode("utf-8-sig"))


DORK = [("Name", "name", 24), ("Role", "role", 24), ("Company", "company", 30), ("Email", "email", 34),
        ("Email check", "email_check", 22), ("Phone", "phone", 22), ("Link", "url", 50), ("Found by", "kind", 12),
        ("Added", "created", 20)]


def dork_file(rows, fmt):
    """Dork finds the user has reviewed and approved."""
    if fmt == "csv":
        return to_csv(rows, DORK)
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, "Approved by you", DORK, rows)
    wb.properties.creator = about.CREDIT
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
