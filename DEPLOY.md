# Put LeadScout online (Render + Supabase)

Online, people must sign in, and each person's lists and leads are saved in your Supabase project.

## 1. Supabase
1. Open your project > **SQL Editor** > New query. Paste all of `supabase/schema.sql` and press **Run**.
2. **Project Settings > API Keys**: copy the **publishable** (or `anon`) key. Never use the secret key.
3. **Authentication > Sign In / Providers > Email**: keep Email on and turn **Confirm email OFF**. LeadScout confirms
   addresses itself with its own emailed code.

## Sign-up emails (from your Gmail)
Free hosts block normal mail sending, so a small script inside your Gmail account sends the codes.
1. Signed in to that Gmail, open https://script.google.com > **New project**. Paste all of `mail/gmail-sender.gs`.
2. **Project Settings > Script properties**: add `SECRET` with a long random value you make up.
3. **Deploy > New deployment > Web app**. Execute as **Me**, access **Anyone**. Approve the permission prompt and copy
   the address ending in `/exec`.
4. In Render, under **Environment**, set `MAIL_WEBHOOK_URL` (that address) and `MAIL_WEBHOOK_SECRET` (the same value).

A normal Gmail account can send about 100 such emails a day.

## 2. Render
1. Push this project to GitHub.
2. On render.com: **New > Blueprint**, pick the repository.
3. Enter `SUPABASE_KEY` (from step 1) and `LEADSCOUT_ALLOWED_EMAILS` (the addresses that may sign in,
   separated by commas; `@company.com` allows a whole company). Leave it empty only if anyone may join.
4. Deploy, open the address Render shows, and press **Create account**.

## Know the limits
- The free plan sleeps when idle: open the link a minute before someone looks. Sign in again after a restart.
- A search that is running when the server restarts stops; what was already saved stays.
- Free search engines often block servers, and servers usually block the free email check. API keys avoid both.
- Every running search uses the same small server, so this suits a small team.
