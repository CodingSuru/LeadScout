# Put LeadScout online (Render + Supabase)

Online, people must sign in, and each person's lists and leads are saved in your Supabase project.

## 1. Supabase
1. Open your project > **SQL Editor** > New query. Paste all of `supabase/schema.sql` and press **Run**.
2. **Project Settings > API Keys**: copy the **publishable** (or `anon`) key. Never use the secret key.
3. **Authentication > Sign In / Providers > Email**: keep Email on. With "Confirm email" on, new users must click a
   link first; Supabase's built-in mail sends only a few messages an hour, so for a small demo you may turn it off.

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
