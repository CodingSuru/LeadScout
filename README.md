<div align="center">

<img src="static/logo.svg" width="96" alt="LeadScout logo">

# LeadScout

### AI lead gen 2.0

Describe your ideal customer to your own AI chat. LeadScout finds matching companies, their decision makers and
their published business contacts, and tells you why each one is worth contacting.

**By [Suryansh Singh](https://codingsuru.github.io/)**

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-00C2CB)
![Flask](https://img.shields.io/badge/built%20with-Flask-000000)
![Runs locally](https://img.shields.io/badge/runs-on%20your%20computer-FFD700)
![Licence](https://img.shields.io/badge/licence-personal%20use-FF00FF)

<a href="videos/leadscout-launch.mp4"><img src="videos/preview.gif" width="720" alt="LeadScout preview: tap to watch the launch video"></a>

</div>

## Watch

| Launch video (1.5 minutes) | Complete guide (8 minutes) |
|:---:|:---:|
| [![Watch the launch video](videos/launch.png)](videos/leadscout-launch.mp4) | [![Watch the complete guide](videos/guide.png)](videos/leadscout-guide.mp4) |
| What LeadScout is and does | Every screen, step by step, with voice and captions |

Click a picture to open the video. If GitHub does not play it, use the download button on that page.
All companies, people and numbers shown are **made-up sample data**.

<details>
<summary><b>Guide video chapters</b></summary>

| Time | Chapter | Time | Chapter |
|---|---|---|---|
| 0:00 | Welcome | 5:03 | Results and filters |
| 0:17 | What it does | 5:34 | Buying signals |
| 0:42 | Install | 5:45 | Why this lead |
| 1:29 | First visit | 6:02 | Status |
| 2:00 | The screen | 6:12 | Follow up |
| 2:09 | Step 1: copy the prompt | 6:20 | Other tabs |
| 2:23 | Step 2: tell your AI | 6:49 | Export |
| 3:07 | Step 3: paste and search | 7:03 | Do not contact |
| 3:25 | Searching | 7:14 | API search |
| 4:02 | Settings | 7:33 | Help and limits |
| 4:15 | Backup search | 7:44 | Contact |
| 4:37 | Needs review | 7:55 | Use it responsibly |

</details>

## Contents
- [How it works](#how-it-works)
- [Install](#install)
- [Your first leads](#your-first-leads)
- [The screens](#the-screens)
- [Three ways to search](#three-ways-to-search)
- [What it collects](#what-it-collects)
- [How much to trust a lead](#how-much-to-trust-a-lead)
- [Working your leads](#working-your-leads)
- [Settings](#settings)
- [Your own API keys](#your-own-api-keys)
- [Online, with sign-in](#online-with-sign-in)
- [Troubleshooting](#troubleshooting)
- [Privacy, safety and the law](#privacy-safety-and-the-law)
- [For developers](#for-developers)
- [Licence](#licence)

## How it works

```mermaid
flowchart LR
  A[You describe your customer<br>to your AI chat] --> B[AI writes a search plan]
  B --> C[LeadScout reads public<br>company websites]
  C --> D{Does the company fit?}
  D -- No --> E[Skipped, with the reason]
  D -- Yes --> F[Decision makers, contacts,<br>buying signals]
  F --> G[You check, contact,<br>follow up, export]
  C -- blocked or empty --> H[Backup dork search]
  H --> I[You approve each find]
  I --> G
```

No AI key is needed: you use the AI chat you already have, by copying and pasting. LeadScout itself runs no AI model
and needs no graphics card.

## Install

You need [Python](https://www.python.org/downloads/) **3.10 or newer** and an internet connection.

### Windows
1. Install Python. On the first screen of the installer, tick **Add python.exe to PATH**.
2. Get the project: **Code > Download ZIP** at the top of this page, then unzip it. (Or
   `git clone https://github.com/codingsuru/leadscout.git`.)
3. Double-click **`start.bat`**.

The first start installs the packages, which takes a few minutes. LeadScout then opens in your browser at
`http://127.0.0.1:5000`. Keep the black window open while you use it, and close it to stop.

### macOS and Linux
These steps are not tested yet.

```bash
git clone https://github.com/codingsuru/leadscout.git
cd leadscout
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python app.py        # then open http://127.0.0.1:5000
```

### Optional extras
`requirements-optional.txt` adds better first-name recognition, reading contacts shown as pictures, and opening pages
that need JavaScript. Each has its own licence.

## Your first leads

### Step 1: copy the prompt
On **Auto search**, press **Copy prompt**. You do not need to edit it.

### Step 2: tell your AI
Paste it into ChatGPT, Claude or another AI chat. It asks for these details (only the first two are essential):

| Question | Example |
|---|---|
| **What do you sell?** | Payroll software for factories, Rs 50 per employee per month |
| **Which leads do you need?** | Manufacturing companies |
| Where are they? | Surat and Ahmedabad |
| Whom do you want to reach? | HR head, factory owner |
| What company size? | 50 to 500 employees |
| Anything to avoid? | Staffing agencies |

The AI replies with a block of code: your search plan, including backup searches. Do not include anything you would not
want to share with an AI service.

### Step 3: paste and search
Copy the **whole reply**, paste it into box 3 and press **Search leads**. Choose a lead list to save into. Companies
already in that list are skipped, so you can run it again for more.

![The three steps screen](docs/screenshots/1-three-steps.png)

## The screens

| Search progress | Results |
|:---:|:---:|
| ![Search progress](docs/screenshots/2-search-progress.png) | ![Results](docs/screenshots/3-results.png) |
| Live counts and a log of every company checked | All your leads in one table, with filters |
| **Why this lead** | **Backup search notice** |
| ![Why this lead](docs/screenshots/4-why-this-lead.png) | ![Backup search notice](docs/screenshots/5-backup-search.png) |
| Why now, why this company, who to contact and how | Tells you why it switched methods |
| **Needs review** | **API search** |
| ![Needs review](docs/screenshots/6-needs-review.png) | ![API search](docs/screenshots/7-api-search.png) |
| Nothing from a dork search counts until you approve it | Uses only the services whose keys you enter |
| **Follow up** | |
| ![Follow up](docs/screenshots/8-follow-up.png) | |
| Everyone due today or earlier | |

The **Results** tabs are: All leads, Follow up, Needs review, Companies, Decision makers, Unconfirmed and Skipped.

## Three ways to search

| Method | Cost | What it does | Do you check it? |
|---|---|---|---|
| **Auto search** | Free | Finds companies that fit your plan and reads their websites | Check before contacting |
| **Dork search** | Free | Runs when Auto search is blocked or finds nothing; uses advanced search-engine queries | **Yes, approve each find** |
| **API search** | Your provider's price | Asks only the paid services you connected; reads no websites | Check before contacting |

Free search engines limit automated use. If both free methods are blocked, open **Results > Needs review >
Google queries**, run the searches in Google yourself and paste the results back with **Paste Google results**.

## What it collects
- **Company:** name, legal name, website, description, industry\*, employees, founded, revenue\*, address, city, state,
  country, postcode, other locations, registration numbers (GSTIN, CIN, VAT), technology, mail provider, careers and
  contact pages.
- **Reach:** company and direct phones with type (mobile, landline, toll-free), WhatsApp, emails by department,
  company LinkedIn and other social profiles.
- **People:** name, role, seniority, department, email with status, confidence score, direct phone, LinkedIn link (when
  the company's site or your provider gives it) and the source page.

A field is filled only when the company publishes it or a provider you connected returns it. \*Mostly from Apollo.

**Buying signals** (hiring, funding, expansion, launches, tool changes) are read from a company's own careers and news
pages, each with a proof link.

## How much to trust a lead
No lead tool is 100% accurate. LeadScout labels each email instead:

| Status | Meaning |
|---|---|
| **Verified** | A mail server or your verification service accepted the mailbox |
| **Published online** | Seen in public, but the mailbox was not tested |
| **Unconfirmed** | A guess or an unverified provider address, kept in its own tab |

A failed address is never offered as a way to reach someone. Signals can be missed or misread, so open the proof link
before you mention one.

## Working your leads
- **Why:** press it on any lead for the reasons and the best route.
- **Status:** New, Contacted, Replied, Won or Lost, with a note and a follow-up date. Reminders appear inside the app.
- **Filters:** search method, date, contact type, confidence, status, buying signal and free text.
- **Export:** Excel or CSV, following your filters.
- **Do not contact** (**Results > Manage**): listed emails and domains are not collected and are left out of exports.
- **Manage** also lets you reuse a list's search plan or delete a list.

## Settings
On **Search progress**, set **Target leads** and **Min company fit** (0 to 100; higher is stricter). **Settings** lets
you keep only leads with an email, a phone or both, and change search limits. The defaults are a good start.

## Your own API keys
All optional, entered on the **API search** page and kept in your browser.

| Provider | Used for |
|---|---|
| Brave Search, Google Places | finding more companies (Places also gives address and phone) |
| Hunter, Apollo | decision makers and emails; Apollo also company facts |
| Prospeo | filling in missing emails |
| Reacher (self-hosted, open source), ZeroBounce, MillionVerifier | email verification |

Each has a per-run call limit, and calls can cost credits, so start small. A rejected key or empty quota turns that
provider off for the run. These integrations follow the providers' documentation and have been tested with simulated
answers only, so try a small search first with each real key.

## Online, with sign-in
LeadScout can also run on a server for a small team. People sign in, and each person's lists and leads are saved in
your own [Supabase](https://supabase.com) project, where database rules stop them seeing each other's data.

Follow **[DEPLOY.md](DEPLOY.md)** (Supabase and Render). This mode is new and has been tested against a simulated
Supabase. Hosting it for other people needs the author's permission; see [Licence](#licence).

## Troubleshooting

| Problem | What to do |
|---|---|
| `start.bat` says Python is needed | Install Python 3.10 or newer and tick **Add python.exe to PATH** |
| "Something is already running" | Close the other LeadScout window, or set `LEADSCOUT_PORT` to another number |
| Package installation fails | Check your internet connection and run `start.bat` again |
| The AI reply is not accepted | Copy the whole reply, including the first `{` and last `}` |
| No companies found | Widen the places or industries, lower **Min company fit**, or wait if search engines are blocking you |
| Emails stay "not verified" | Many networks block the free check; add a verification key on **API search** |
| Something went wrong | Read `leadscout.log` in the project folder |

## Privacy, safety and the law
- On your computer, your data stays in `leads.db`, and the app answers only your own browser.
- The crawler obeys robots.txt and will not request addresses inside your own network.
- The **Contact** page sends your message to the author through [FormSubmit](https://formsubmit.co).
- When the app hits an error it sends the author a short report (error type, place in the code, system version) with
  emails, web addresses, phone numbers and folder names removed, and no leads. Turn it off on the **Contact** page.
- **You are responsible for how you contact people.** Follow DPDP and DND (India), GDPR and CAN-SPAM: have a relevant
  business reason, include an opt-out and respect it.

## For developers

```
app.py            web server and routes
core/             search, scoring, people, verification, signals, export, sign-in
templates/        the screens
static/           logo and guide pictures
external/         vendored email verifier (MIT)
supabase/         database script for online mode
tests/            automated tests
videos/, docs/    videos and pictures for this page
```

Run the tests with `pip install pytest` and then `python -m pytest tests`.

**Built with:** Flask, requests, BeautifulSoup, libphonenumber, tldextract, dnspython, ddgs, wordfreq, openpyxl,
[koprjaa/email-verifier](external/email_verifier), and optionally SearxNG, Reacher, Playwright and RapidOCR.
The videos were made with Kokoro text to speech, Playwright, Pillow and FFmpeg. Third-party licences are listed in
[NOTICE.md](NOTICE.md).

## Licence
Copyright (c) 2026 Suryansh Singh. All rights reserved. The code is public to read and free for your own personal or
internal use. Redistributing it, hosting it for others or removing the credit is not allowed. See [LICENSE](LICENSE).

<div align="center">

**[Meet the creator](https://codingsuru.github.io/)**

</div>
#   L e a d S c o u t  
 