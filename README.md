<img src="static/logo.svg" width="64" alt="LeadScout logo">

# LeadScout

**By [Suryansh Singh](https://codingsuru.github.io/).** Copyright (c) 2026. All rights reserved; see [LICENSE](LICENSE).

**AI lead gen 2.0.** New here? Watch these first.

| Launch video | Complete guide |
|---|---|
| [![Watch the LeadScout launch video](videos/launch.png)](videos/leadscout-launch.mp4) | [![Watch the LeadScout guide video](videos/guide.png)](videos/leadscout-guide.mp4) |

The screens in both videos show made-up sample data.

## Start in 3 steps
1. Press **Copy prompt**.
2. Paste it into ChatGPT, Claude or any AI chat and answer its questions: what you sell, which leads, where, whom to reach.
3. Paste the AI's reply and press **Search leads**.

The reply also holds backup dork searches, used if the automatic crawl fails.

## Three ways to find leads
1. **Auto search** (free): finds companies that fit your profile and reads their websites. If it is blocked or finds
   nothing, it switches to **dork search** by itself and tells you why.
2. **Dork search**: advanced search-engine queries. Every find waits under Results > Needs review and counts only after
   you approve it. There you can also open the queries in Google and paste the results back.
3. **API search**: uses only the services whose keys you enter. No websites are crawled.

## Beyond finding leads
- **Buying signals:** hiring, funding, expansion, launches and tool changes read from a company's own careers and news
  pages, each with a proof link. Some are missed or misread, so open the proof before using one.
- **Why card:** press **Why** on a lead to see why now, why this company, and who to approach and how.
- **Status and follow-ups:** New, Contacted, Replied, Won, Lost, with notes and dates. Due ones show under **Follow up**.

**Results** shows all three, filtered by method, date, contact type, confidence and text.

## Run
You need [Python](https://www.python.org/downloads/) 3.10 or newer (tick "Add python.exe to PATH" when installing).

**Windows:** download this repository (Code > Download ZIP), unzip it, and double-click `start.bat`. The first start
installs the packages; after that it opens LeadScout in your browser. Keep the window open while you use it.

**macOS or Linux** (not tested yet):

    python3 -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    python app.py        # open http://127.0.0.1:5000

Optional extras are listed in `requirements-optional.txt`. To use another port, set `LEADSCOUT_PORT`.
Your data stays on your computer in `leads.db`.

## What it collects
- **Company**: name, legal name, website, description, industry*, employees, founded, revenue*, address, city, state,
  country, postcode, other locations, registration numbers (GSTIN, CIN, VAT), technology, mail provider, careers and
  contact pages.
- **Reach**: company and direct phones with type (mobile / landline / toll-free), WhatsApp, emails by department,
  company LinkedIn and other social profiles.
- **People**: name, role, seniority, department, email with status, confidence score, direct phone, LinkedIn link (when the
  company's own site or your provider gives it), source page.

Fields are filled only when the company publishes them or a provider you connected returns them. *Mostly from Apollo.

## Accuracy
No lead tool can be 100% accurate. LeadScout instead tells you how much to trust each row:
- **Verified**: a mail server or your verification provider accepted the mailbox.
- **Published online**: seen in public, not mailbox-tested.
- **Unconfirmed**: guesses and unverified provider addresses, kept in their own tab.
- A failed address is never offered as a way to reach someone.

## Your own API keys (all optional, API search page)
| Provider | Used for |
|---|---|
| Brave Search, Google Places | finding more companies (Places also gives address and phone) |
| Hunter, Apollo | decision makers and emails; Apollo also company facts |
| Prospeo | filling in missing emails |
| Reacher (self-hosted, open source), ZeroBounce, MillionVerifier | verification |

Each has a per-run call limit. A rejected key or empty quota turns that provider off for the run. Provider calls can cost
credits, so start with a small limit. The integrations follow the providers' public documentation and are tested with
simulated answers only; run a small search first with each real key.

## Open-source parts
libphonenumber (`phonenumbers`), Public Suffix List (`tldextract`), `dnspython`, `ddgs`, `wordfreq`, `gender-guesser`,
`koprjaa/email-verifier` (vendored), and optionally SearxNG, Reacher, Playwright and RapidOCR.

## Privacy and safety
- The app answers only on 127.0.0.1 and refuses requests from other websites.
- The crawler obeys robots.txt and will not request addresses inside your own network.
- **Do-not-contact list** (Results > Manage): listed emails and domains are not collected and are hidden from exports.
- Follow DPDP/DND (India), GDPR and CAN-SPAM: include an opt-out and use a separate sending domain.

## Tests
    python -m pytest tests

## Contact and error reports
The **Contact** page sends your message to the creator through [FormSubmit](https://formsubmit.co).
When the app hits an error it also sends the creator a short report: error type, place in the code and system version.
Emails, web addresses, phone numbers and folder names are removed, and no leads are sent. Switch it off on the Contact page.
