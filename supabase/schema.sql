-- LeadScout online mode. Run this once: Supabase dashboard > SQL Editor > New query > paste > Run.
-- Row level security: every user can read and change only their own rows.

create table if not exists public.leadscout_rows (
  user_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  tbl        text not null,          -- projects, versions, companies, people, dork_leads, lead_status, suppression, profile
  pk         text not null,
  data       jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (user_id, tbl, pk)
);

create table if not exists public.leadscout_logins (
  id      bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  email   text,
  at      timestamptz not null default now()
);

alter table public.leadscout_rows enable row level security;
alter table public.leadscout_logins enable row level security;

drop policy if exists "own rows" on public.leadscout_rows;
create policy "own rows" on public.leadscout_rows for all to authenticated
  using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

drop policy if exists "add own sign-in" on public.leadscout_logins;
create policy "add own sign-in" on public.leadscout_logins for insert to authenticated
  with check ((select auth.uid()) = user_id);

drop policy if exists "see own sign-ins" on public.leadscout_logins;
create policy "see own sign-ins" on public.leadscout_logins for select to authenticated
  using ((select auth.uid()) = user_id);

revoke all on public.leadscout_rows, public.leadscout_logins from anon;
grant select, insert, update, delete on public.leadscout_rows to authenticated;
grant select, insert on public.leadscout_logins to authenticated;

-- Easy-to-read lists for the Table Editor (they follow the same access rules).
create or replace view public.leadscout_leads with (security_invoker = true) as
  select user_id, data->>'name' as name, data->>'role' as role, data->>'domain' as company_website,
         data->>'email' as email, data->>'created' as found_at
  from public.leadscout_rows where tbl = 'people';

create or replace view public.leadscout_companies with (security_invoker = true) as
  select user_id, data->>'name' as company, data->>'domain' as website, data->>'fit' as fit,
         data->>'status' as status, data->>'phone' as phone
  from public.leadscout_rows where tbl = 'companies';

revoke all on public.leadscout_leads, public.leadscout_companies from anon;
grant select on public.leadscout_leads, public.leadscout_companies to authenticated;
