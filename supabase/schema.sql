-- PioneersBasket Agent Hub database (already applied to the Supabase project "pioneersbasket.com" on 2026-12-05).
-- Kept here for reference / to rebuild the project.

create table if not exists public.profiles (
  id uuid primary key references auth.users on delete cascade,
  email text, full_name text, agency text,
  approved boolean not null default false,
  is_admin boolean not null default false,
  created_at timestamptz not null default now()
);
create table if not exists public.agent_state (
  user_id uuid primary key references auth.users on delete cascade,
  state jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);
alter table public.profiles enable row level security;
alter table public.agent_state enable row level security;

-- helpers live in a schema the website API cannot reach
create schema if not exists private;
grant usage on schema private to authenticated;
create or replace function private.pb_is_admin() returns boolean language sql stable security definer set search_path = public as $$
  select coalesce((select is_admin from public.profiles where id = (select auth.uid())), false) $$;
create or replace function private.pb_is_approved() returns boolean language sql stable security definer set search_path = public as $$
  select coalesce((select approved from public.profiles where id = (select auth.uid())), false) $$;
revoke all on function private.pb_is_admin() from public, anon;
revoke all on function private.pb_is_approved() from public, anon;
grant execute on function private.pb_is_admin() to authenticated;
grant execute on function private.pb_is_approved() to authenticated;

-- privileges: signed-out visitors get nothing; only the approval flag can be updated
revoke all on public.profiles, public.agent_state from anon;
grant usage on schema public to authenticated;
grant select on public.profiles to authenticated;
grant update (approved) on public.profiles to authenticated;
grant select, insert, update on public.agent_state to authenticated;

-- rules: own profile (admin sees all and approves); approved agents read/write only their own list
create policy "own profile" on public.profiles for select to authenticated using (id = (select auth.uid()) or private.pb_is_admin());
create policy "admin updates" on public.profiles for update to authenticated using (private.pb_is_admin()) with check (private.pb_is_admin());
create policy "own state read" on public.agent_state for select to authenticated using (user_id = (select auth.uid()) and private.pb_is_approved());
create policy "own state insert" on public.agent_state for insert to authenticated with check (user_id = (select auth.uid()) and private.pb_is_approved());
create policy "own state update" on public.agent_state for update to authenticated using (user_id = (select auth.uid()) and private.pb_is_approved()) with check (user_id = (select auth.uid()));

-- new sign-up -> profile waiting for approval
create or replace function private.pb_new_user() returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, email, full_name, agency)
  values (new.id, new.email, new.raw_user_meta_data->>'full_name', new.raw_user_meta_data->>'agency')
  on conflict (id) do nothing;
  return new;
end $$;
revoke all on function private.pb_new_user() from public, anon, authenticated;
create trigger pb_on_signup after insert on auth.users for each row execute function private.pb_new_user();

-- After signing up on pioneersbasket.com/agents with your own email, make yourself the admin:
-- update public.profiles set approved = true, is_admin = true where email = 'YOUR-EMAIL';
