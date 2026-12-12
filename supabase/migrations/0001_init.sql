-- Prosfores — initial schema (members, Premium entitlements, research panel).
--
-- Target: Supabase Postgres (auth.users, auth.uid(), auth.jwt(), the anon /
-- authenticated / service_role roles). Tested locally against Postgres 16 with
-- supabase/tests/00_local_shim.sql standing in for those pieces.
--
-- Principles (see docs/DATABASE_SCHEMA.md):
--   * Premium status is computed here, server-side, from an append-only ledger
--     of grants. The browser never decides it.
--   * Every reward is idempotent: one grant per idempotency key, one completion
--     per (survey, respondent), one use per callback nonce.
--   * Day stacking: a reward extends from max(now, current Premium end).
--   * The 7-day trial is granted once per account AND once per e-mail address
--     (a salted hash survives account deletion, so delete-and-re-register does
--     not mint a second trial; the address itself is not kept).
--   * Research data (panel profile, answers' metadata) is readable only by staff
--     roles, and admin access requires MFA (aal2).
--   * Row Level Security is on for every table. Mutations that touch money-like
--     state (days of Premium) happen only inside SECURITY DEFINER functions.

create extension if not exists pgcrypto with schema extensions;

-- ---------------------------------------------------------------- enums
create type public.gender as enum ('female', 'male', 'other', 'no_answer');
create type public.age_group as enum ('18-24', '25-34', '35-44', '45-54', '55-64', '65-74', '75+', 'no_answer');
create type public.grant_kind as enum ('trial', 'survey_reward', 'admin', 'paid');
create type public.invitation_state as enum
  ('invited', 'opened', 'started', 'completed', 'screened_out', 'over_quota', 'quality_fail', 'declined', 'expired');
create type public.staff_role as enum ('admin', 'researcher', 'analyst', 'support');
create type public.consent_purpose as enum ('terms', 'privacy', 'panel', 'email_lifecycle', 'email_marketing', 'analytics');

-- ---------------------------------------------------------------- geography
-- ISO 3166-2:GR region codes; regional units per Kallikratis (N. 3852/2010).
create table public.regions (
  code text primary key check (code ~ '^[A-M]$'),
  name text not null unique,
  sort smallint not null
);
create table public.regional_units (
  id smallint generated always as identity primary key,
  region_code text not null references public.regions(code),
  name text not null,
  unique (region_code, name)
);

-- ---------------------------------------------------------------- staff / RBAC
create table public.staff (
  user_id uuid primary key references auth.users(id) on delete cascade,
  role public.staff_role not null,
  created_at timestamptz not null default now(),
  created_by uuid references auth.users(id)
);

-- Inside SECURITY DEFINER, current_user is the owner, so the caller's role is
-- read from the JWT, as Supabase sets it.
create function public.is_service() returns boolean
language sql stable as $$ select coalesce(auth.jwt() ->> 'role', '') = 'service_role' $$;

create function public.staff_role_of(uid uuid) returns public.staff_role
language sql stable security definer set search_path = public as $$
  select role from public.staff where user_id = uid and (uid = auth.uid() or public.is_service()) $$;

-- Staff checks require an MFA session (Supabase sets aal = 'aal2' after TOTP).
create function public.is_staff(roles public.staff_role[] default null) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from public.staff s
    where s.user_id = auth.uid()
      and (roles is null or s.role = any(roles))
  ) and coalesce(auth.jwt() ->> 'aal', '') = 'aal2' $$;

-- ---------------------------------------------------------------- members
create table public.profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  gender public.gender not null,
  age_group public.age_group not null,
  region_code text not null references public.regions(code),
  regional_unit_id smallint not null references public.regional_units(id),
  adult_confirmed_at timestamptz not null,           -- 18+ declaration
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  -- UTM / referral of the signup, for funnel and cohort analysis only.
  signup_source jsonb not null default '{}'::jsonb
);

-- The regional unit must belong to the chosen region.
create function public.check_profile_unit() returns trigger
language plpgsql set search_path = public as $$
begin
  if not exists (select 1 from public.regional_units u
                 where u.id = new.regional_unit_id and u.region_code = new.region_code) then
    raise exception 'regional unit % is not in region %', new.regional_unit_id, new.region_code
      using errcode = '23514';
  end if;
  new.updated_at := now();
  return new;
end $$;
create trigger profiles_unit before insert or update on public.profiles
  for each row execute function public.check_profile_unit();

-- Panel membership is separate and optional (its own consent).
create table public.panel_members (
  user_id uuid primary key references auth.users(id) on delete cascade,
  opted_in_at timestamptz not null default now(),
  opted_out_at timestamptz,
  -- Further research attributes, collected only after panel opt-in.
  attributes jsonb not null default '{}'::jsonb
);

-- Append-only consent records: what was agreed, which text version, when.
create table public.consents (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  purpose public.consent_purpose not null,
  granted boolean not null,
  text_version text not null,
  source text not null,                  -- e.g. 'signup', 'settings', 'unsubscribe_link'
  created_at timestamptz not null default now()
);
create index consents_user on public.consents (user_id, purpose, created_at desc);

create function public.current_consent(uid uuid, p public.consent_purpose) returns boolean
language sql stable security definer set search_path = public as $$
  select coalesce((select granted from public.consents
                   where user_id = uid and purpose = p order by created_at desc, id desc limit 1), false) $$;

-- ---------------------------------------------------------------- entitlements
-- Append-only ledger. premium_until is derived, never stored on the client.
create table public.entitlement_grants (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  kind public.grant_kind not null,
  starts_at timestamptz not null,
  ends_at timestamptz not null check (ends_at > starts_at),
  idempotency_key text not null unique,
  reason text,
  revoked_at timestamptz,
  created_at timestamptz not null default now(),
  created_by uuid references auth.users(id)
);
create index grants_user on public.entitlement_grants (user_id, ends_at desc);
-- One trial per account, enforced by the database.
create unique index grants_one_trial on public.entitlement_grants (user_id) where kind = 'trial';

-- One trial per e-mail address across account deletions. Only a salted hash.
create table public.trial_claims (
  email_hash bytea primary key,
  claimed_at timestamptz not null default now()
);

-- Internal (not granted to clients): any user's Premium end.
create function public.premium_until(uid uuid) returns timestamptz
language sql stable security definer set search_path = public as $$
  select max(ends_at) from public.entitlement_grants
  where user_id = uid and revoked_at is null $$;

-- Client-facing: the caller's own status only.
create function public.my_premium_until() returns timestamptz
language sql stable security definer set search_path = public as $$
  select public.premium_until(auth.uid()) $$;
create function public.is_premium() returns boolean
language sql stable security definer set search_path = public as $$
  select coalesce(public.premium_until(auth.uid()) > now(), false) $$;

-- Grants `days` of Premium starting at max(now, current end). Serialised per
-- user with an advisory transaction lock so two rewards cannot both read the
-- same "current end". Idempotent on `key`: a repeat returns the first grant.
create function public.grant_days(uid uuid, k public.grant_kind, days integer, key text, why text default null)
returns public.entitlement_grants
language plpgsql security definer set search_path = public as $$
declare
  existing public.entitlement_grants;
  base timestamptz;
  g public.entitlement_grants;
begin
  if days <= 0 or days > 366 then raise exception 'days out of range: %', days; end if;
  perform pg_advisory_xact_lock(hashtextextended('grant:' || uid::text, 0));
  select * into existing from public.entitlement_grants where idempotency_key = key;
  if found then
    if existing.user_id <> uid then raise exception 'idempotency key reused for another user'; end if;
    return existing;
  end if;
  base := greatest(now(), coalesce(public.premium_until(uid), now()));
  insert into public.entitlement_grants (user_id, kind, starts_at, ends_at, idempotency_key, reason, created_by)
  values (uid, k, base, base + make_interval(days => days), key, why, auth.uid())
  returning * into g;
  return g;
end $$;

-- Called by the signup flow (server-side, service role) after OTP verification.
create function public.start_trial(uid uuid, email text) returns public.entitlement_grants
language plpgsql security definer set search_path = public, extensions as $$
declare
  pepper text := current_setting('app.email_pepper', true);
  h bytea;
  g public.entitlement_grants;
begin
  if pepper is null or length(pepper) < 16 then
    raise exception 'app.email_pepper is not configured';
  end if;
  if not exists (select 1 from public.profiles where user_id = uid) then
    raise exception 'profile required before trial';
  end if;
  select * into g from public.entitlement_grants where user_id = uid and kind = 'trial';
  if found then return g; end if;                     -- idempotent for the same account
  h := extensions.hmac(lower(trim(email)), pepper, 'sha256');
  begin
    insert into public.trial_claims (email_hash) values (h);
  exception when unique_violation then
    raise exception 'trial already used for this e-mail' using errcode = 'P0001';
  end;
  return public.grant_days(uid, 'trial', 7, 'trial:' || uid::text, '7-day welcome trial');
end $$;

-- ---------------------------------------------------------------- surveys
create table public.survey_providers (
  code text primary key,                 -- e.g. 'internal', 'qualtrics', 'limesurvey'
  name text not null,
  -- Name of the server-side secret used to verify callbacks. The secret itself
  -- lives in the hosting platform's encrypted env, never in this table.
  callback_secret_env text not null,
  active boolean not null default true
);

create table public.surveys (
  id uuid primary key default gen_random_uuid(),
  code text not null unique,
  title text not null,
  provider_code text not null references public.survey_providers(code),
  -- {respondent_id} is replaced with the pseudonymous id; nothing else is passed.
  entry_url_template text not null check (entry_url_template like '%{respondent_id}%'),
  est_minutes smallint not null check (est_minutes between 1 and 90),
  reward_days smallint not null default 30 check (reward_days between 1 and 90),
  reward_on_screen_out boolean not null default false,
  reward_on_over_quota boolean not null default false,
  opens_at timestamptz not null,
  closes_at timestamptz not null check (closes_at > opens_at),
  target_completes integer not null check (target_completes > 0),
  status text not null default 'draft' check (status in ('draft', 'live', 'paused', 'closed')),
  created_at timestamptz not null default now(),
  created_by uuid references auth.users(id)
);

-- Quota cells. NULL in a dimension = "any".
create table public.survey_quota_cells (
  id bigint generated always as identity primary key,
  survey_id uuid not null references public.surveys(id) on delete cascade,
  gender public.gender,
  age_group public.age_group,
  region_code text references public.regions(code),
  target integer not null check (target >= 0),
  filled integer not null default 0 check (filled >= 0),
  constraint quota_not_overfilled check (filled <= target),
  unique nulls not distinct (survey_id, gender, age_group, region_code)
);

-- Pseudonymous respondent: the provider only ever sees respondent_id.
create table public.survey_invitations (
  id bigint generated always as identity primary key,
  survey_id uuid not null references public.surveys(id) on delete cascade,
  user_id uuid references auth.users(id) on delete set null,   -- nulled on account deletion
  respondent_id uuid not null unique default gen_random_uuid(),
  quota_cell_id bigint references public.survey_quota_cells(id),
  state public.invitation_state not null default 'invited',
  invited_at timestamptz not null default now(),
  opened_at timestamptz,
  started_at timestamptz,
  finished_at timestamptz,
  expires_at timestamptz not null,
  reminder_count smallint not null default 0,
  last_reminder_at timestamptz,
  reward_grant_id bigint references public.entitlement_grants(id),
  unique (survey_id, user_id)
);
create index invitations_state on public.survey_invitations (survey_id, state);

-- Every callback is kept (anti-replay and audit). nonce is unique per provider.
create table public.survey_callbacks (
  id bigint generated always as identity primary key,
  provider_code text not null references public.survey_providers(code),
  nonce text not null,
  respondent_id uuid not null,
  outcome text not null,
  received_at timestamptz not null default now(),
  result text not null,                  -- 'applied', 'duplicate', 'unknown_respondent', 'invalid_transition'
  unique (provider_code, nonce)
);

create function public.cell_for(s uuid, uid uuid) returns bigint
language sql stable security definer set search_path = public as $$
  -- Most specific matching cell wins (more non-null dimensions first).
  select c.id from public.survey_quota_cells c join public.profiles p on p.user_id = uid
  where c.survey_id = s
    and (c.gender is null or c.gender = p.gender)
    and (c.age_group is null or c.age_group = p.age_group)
    and (c.region_code is null or c.region_code = p.region_code)
  order by (c.gender is not null)::int + (c.age_group is not null)::int + (c.region_code is not null)::int desc, c.id
  limit 1 $$;

-- Random selection within a quota cell: panel members who opted in, gave
-- current panel consent, match the cell and have not been invited before.
create function public.invite_random(s uuid, cell bigint, n integer, valid_days integer default 14)
returns integer
language plpgsql security definer set search_path = public as $$
declare
  c public.survey_quota_cells;
  made integer;
begin
  if not public.is_staff(array['admin', 'researcher']::public.staff_role[])
     and not public.is_service() then
    raise exception 'not allowed' using errcode = '42501';
  end if;
  select * into c from public.survey_quota_cells where id = cell and survey_id = s;
  if not found then raise exception 'unknown cell'; end if;
  insert into public.survey_invitations (survey_id, user_id, quota_cell_id, expires_at)
  select s, p.user_id, cell, now() + make_interval(days => valid_days)
  from public.profiles p
  join public.panel_members m on m.user_id = p.user_id and m.opted_out_at is null
  where public.current_consent(p.user_id, 'panel')
    and (c.gender is null or p.gender = c.gender)
    and (c.age_group is null or p.age_group = c.age_group)
    and (c.region_code is null or p.region_code = c.region_code)
    and not exists (select 1 from public.survey_invitations i where i.survey_id = s and i.user_id = p.user_id)
  order by random()
  limit n
  on conflict (survey_id, user_id) do nothing;
  get diagnostics made = row_count;
  insert into public.audit_log (actor, action, target, details)
  values (auth.uid(), 'invite_random', s::text, jsonb_build_object('cell', cell, 'requested', n, 'invited', made));
  return made;
end $$;

-- Server-to-server completion callback. The HMAC signature is verified by the
-- API route before calling this (the secret never enters the database); this
-- function guarantees replay safety, valid transitions, atomic quota and a
-- single reward.
create function public.record_survey_outcome(provider text, callback_nonce text, respondent uuid, outcome text)
returns text
language plpgsql security definer set search_path = public as $$
declare
  inv public.survey_invitations;
  sv public.surveys;
  new_state public.invitation_state;
  cell_ok boolean;
  g public.entitlement_grants;
  res text;
begin
  -- 1. Anti-replay: the nonce is consumed whatever happens next.
  begin
    insert into public.survey_callbacks (provider_code, nonce, respondent_id, outcome, result)
    values (provider, callback_nonce, respondent, outcome, 'pending');
  exception when unique_violation then
    return 'duplicate';
  end;

  new_state := case outcome
    when 'complete' then 'completed' when 'screen_out' then 'screened_out'
    when 'over_quota' then 'over_quota' when 'quality_fail' then 'quality_fail'
    when 'start' then 'started' else null end;

  select * into inv from public.survey_invitations where respondent_id = respondent for update;
  if not found or new_state is null then
    res := case when new_state is null then 'invalid_outcome' else 'unknown_respondent' end;
  else
    select * into sv from public.surveys where id = inv.survey_id;
    if sv.provider_code <> provider then
      res := 'provider_mismatch';
    elsif inv.state in ('completed', 'screened_out', 'over_quota', 'quality_fail', 'expired', 'declined') then
      res := 'already_final';                         -- a second completion never pays twice
    elsif new_state = 'started' then
      update public.survey_invitations set state = 'started', started_at = coalesce(started_at, now())
      where id = inv.id;
      res := 'applied';
    else
      if new_state = 'completed' then
        -- Atomic quota: only succeeds while the cell has room.
        update public.survey_quota_cells set filled = filled + 1
        where id = inv.quota_cell_id and filled < target
        returning true into cell_ok;
        if inv.quota_cell_id is not null and cell_ok is null then
          new_state := 'over_quota';
        end if;
      end if;
      update public.survey_invitations set state = new_state, finished_at = now(),
        started_at = coalesce(started_at, now()) where id = inv.id;
      if inv.user_id is not null and (
           new_state = 'completed'
        or (new_state = 'screened_out' and sv.reward_on_screen_out)
        or (new_state = 'over_quota' and sv.reward_on_over_quota)) then
        g := public.grant_days(inv.user_id, 'survey_reward', sv.reward_days,
                               'survey:' || inv.survey_id || ':' || inv.user_id, sv.code);
        update public.survey_invitations set reward_grant_id = g.id where id = inv.id;
      end if;
      res := 'applied:' || new_state;
    end if;
  end if;
  update public.survey_callbacks set result = res
  where provider_code = provider and nonce = callback_nonce;
  return res;
end $$;

-- Member-side transitions (open / decline). Only on one's own invitation.
create function public.my_invitation_event(invitation bigint, ev text) returns public.invitation_state
language plpgsql security definer set search_path = public as $$
declare s public.invitation_state;
begin
  update public.survey_invitations i set
    state = case when ev = 'open' and i.state = 'invited' then 'opened'
                 when ev = 'decline' and i.state in ('invited', 'opened') then 'declined'
                 else i.state end,
    opened_at = case when ev = 'open' then coalesce(i.opened_at, now()) else i.opened_at end
  where i.id = invitation and i.user_id = auth.uid() and i.expires_at > now()
  returning i.state into s;
  if s is null then raise exception 'no such invitation' using errcode = '42501'; end if;
  return s;
end $$;

create function public.expire_invitations() returns integer
language sql security definer set search_path = public as $$
  with x as (
    update public.survey_invitations set state = 'expired'
    where expires_at <= now() and state in ('invited', 'opened', 'started') returning 1)
  select count(*)::int from x $$;

-- ---------------------------------------------------------------- research benchmarks
-- To be filled from the official ELSTAT census file. Never with guessed numbers.
create table public.population_benchmarks (
  source text not null,                  -- e.g. 'ELSTAT Census 2021'
  reference_year smallint not null,
  gender public.gender not null,
  age_group public.age_group not null,
  region_code text not null references public.regions(code),
  population integer not null check (population >= 0),
  primary key (source, reference_year, gender, age_group, region_code)
);

-- ---------------------------------------------------------------- member features
create table public.favorites (
  user_id uuid not null references auth.users(id) on delete cascade,
  deal_id text not null,
  created_at timestamptz not null default now(),
  primary key (user_id, deal_id)
);

create table public.price_alerts (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  query text,                            -- keyword alert
  deal_key text,                         -- or a specific product key (EAN / normalised title)
  max_price numeric(10, 2) check (max_price > 0),
  created_at timestamptz not null default now(),
  last_sent_at timestamptz,
  check (query is not null or deal_key is not null)
);

-- Premium data lives here, not in public JSON. Written by the pipeline with
-- the service role; readable by Premium members only.
create table public.premium_lists (
  list_date date not null,
  list_key text not null,                -- e.g. 'Τεχνολογία & Ηλεκτρονικά' or '…/Gaming'
  rank smallint not null check (rank between 1 and 15),
  deal jsonb not null,
  primary key (list_date, list_key, rank)
);
create table public.price_points (
  deal_key text not null,
  observed_on date not null,
  price numeric(10, 2) not null check (price >= 0),
  reference_price numeric(10, 2),
  source text not null,
  primary key (deal_key, observed_on, source)
);

-- ---------------------------------------------------------------- email
create table public.email_suppressions (
  email_hash bytea primary key,          -- hmac(lower(email)), same pepper as trial_claims
  reason text not null check (reason in ('unsubscribe', 'bounce', 'complaint', 'manual')),
  created_at timestamptz not null default now()
);
create table public.email_log (
  id bigint generated always as identity primary key,
  user_id uuid references auth.users(id) on delete set null,
  template text not null,
  idempotency_key text not null unique,  -- e.g. 'day3_invite:<user>' — never sent twice
  provider_message_id text,
  status text not null default 'queued',
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------- prompts & analytics
create table public.app_settings (
  key text primary key,
  value jsonb not null,
  updated_at timestamptz not null default now(),
  updated_by uuid references auth.users(id)
);

create table public.analytics_events (
  id bigint generated always as identity primary key,
  anon_id uuid not null,                 -- first-party random id, no fingerprinting
  user_id uuid references auth.users(id) on delete set null,
  name text not null,
  props jsonb not null default '{}'::jsonb,
  utm jsonb not null default '{}'::jsonb,
  experiment jsonb,                      -- {"key": "...", "variant": "..."}
  created_at timestamptz not null default now()
);
create index analytics_name_time on public.analytics_events (name, created_at);

create table public.rate_limits (
  bucket text not null,
  window_start timestamptz not null,
  hits integer not null default 0,
  primary key (bucket, window_start)
);
create function public.rate_limit_hit(bucket_key text, window_seconds integer, max_hits integer) returns boolean
language plpgsql security definer set search_path = public as $$
declare w timestamptz := to_timestamp(floor(extract(epoch from now()) / window_seconds) * window_seconds);
        h integer;
begin
  insert into public.rate_limits as r (bucket, window_start, hits) values (bucket_key, w, 1)
  on conflict (bucket, window_start) do update set hits = r.hits + 1
  returning hits into h;
  return h <= max_hits;
end $$;

-- ---------------------------------------------------------------- audit
create table public.audit_log (
  id bigint generated always as identity primary key,
  actor uuid,
  action text not null,
  target text,
  details jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------- lifecycle
-- Members due for a lifecycle message at `at`. The mailer records each send in
-- email_log with an idempotency key, so a re-run never sends twice.
create function public.lifecycle_due(at timestamptz default now())
returns table (user_id uuid, step text)
language sql stable security definer set search_path = public as $$
  select g.user_id, s.step
  from public.entitlement_grants g
  cross join (values ('day3_invite', interval '72 hours'), ('day5_reminder', interval '120 hours'),
                     ('expired_notice', interval '168 hours')) as s(step, after)
  where g.kind = 'trial' and g.revoked_at is null
    and at >= g.starts_at + s.after
    and at <  g.starts_at + s.after + interval '24 hours'
    and public.current_consent(g.user_id, 'email_lifecycle')
    and not exists (select 1 from public.email_log l
                    where l.idempotency_key = s.step || ':' || g.user_id::text)
    -- A member who already earned a survey reward does not need the reminder.
    and not (s.step <> 'day3_invite' and exists (
      select 1 from public.entitlement_grants r
      where r.user_id = g.user_id and r.kind = 'survey_reward' and r.revoked_at is null)) $$;

-- ---------------------------------------------------------------- account deletion
create function public.delete_my_account() returns void
language plpgsql security definer set search_path = public as $$
declare uid uuid := auth.uid();
begin
  if uid is null then raise exception 'not signed in' using errcode = '42501'; end if;
  insert into public.audit_log (actor, action, target) values (null, 'account_deleted', null);
  -- Cascades remove profile, panel, consents, grants, favorites, alerts.
  -- Invitations keep only the pseudonymous respondent id (user_id set null)
  -- so completed-survey counts stay correct without identifying anyone.
  delete from auth.users where id = uid;
end $$;

-- ---------------------------------------------------------------- RLS
alter table public.regions enable row level security;
alter table public.regional_units enable row level security;
alter table public.staff enable row level security;
alter table public.profiles enable row level security;
alter table public.panel_members enable row level security;
alter table public.consents enable row level security;
alter table public.entitlement_grants enable row level security;
alter table public.trial_claims enable row level security;
alter table public.survey_providers enable row level security;
alter table public.surveys enable row level security;
alter table public.survey_quota_cells enable row level security;
alter table public.survey_invitations enable row level security;
alter table public.survey_callbacks enable row level security;
alter table public.population_benchmarks enable row level security;
alter table public.favorites enable row level security;
alter table public.price_alerts enable row level security;
alter table public.premium_lists enable row level security;
alter table public.price_points enable row level security;
alter table public.email_suppressions enable row level security;
alter table public.email_log enable row level security;
alter table public.app_settings enable row level security;
alter table public.analytics_events enable row level security;
alter table public.rate_limits enable row level security;
alter table public.audit_log enable row level security;

-- Reference data: readable by everyone (signup form needs it).
create policy regions_read on public.regions for select to anon, authenticated using (true);
create policy units_read on public.regional_units for select to anon, authenticated using (true);

-- Own rows.
create policy profile_own_read on public.profiles for select to authenticated using (user_id = auth.uid());
create policy profile_own_insert on public.profiles for insert to authenticated with check (user_id = auth.uid());
create policy profile_own_update on public.profiles for update to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy panel_own on public.panel_members for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy consents_own_read on public.consents for select to authenticated using (user_id = auth.uid());
create policy consents_own_insert on public.consents for insert to authenticated with check (user_id = auth.uid());
create policy grants_own_read on public.entitlement_grants for select to authenticated using (user_id = auth.uid());
create policy invitations_own_read on public.survey_invitations for select to authenticated using (user_id = auth.uid());
create policy favorites_own on public.favorites for all to authenticated
  using (user_id = auth.uid() and public.is_premium()) with check (user_id = auth.uid() and public.is_premium());
create policy alerts_own on public.price_alerts for all to authenticated
  using (user_id = auth.uid() and public.is_premium()) with check (user_id = auth.uid() and public.is_premium());

-- Members see the survey they are invited to (title, minutes, reward) only.
create policy surveys_invited_read on public.surveys for select to authenticated using (
  exists (select 1 from public.survey_invitations i where i.survey_id = surveys.id and i.user_id = auth.uid()));

-- Premium data: Premium members only.
create policy premium_lists_read on public.premium_lists for select to authenticated using (public.is_premium());
create policy price_points_read on public.price_points for select to authenticated using (public.is_premium());

-- Staff (MFA required inside is_staff).
create policy staff_self_read on public.staff for select to authenticated using (user_id = auth.uid());
create policy staff_admin_all on public.staff for all to authenticated
  using (public.is_staff(array['admin']::public.staff_role[])) with check (public.is_staff(array['admin']::public.staff_role[]));
create policy profiles_staff_read on public.profiles for select to authenticated
  using (public.is_staff(array['admin', 'researcher', 'analyst']::public.staff_role[]));
create policy panel_staff_read on public.panel_members for select to authenticated
  using (public.is_staff(array['admin', 'researcher']::public.staff_role[]));
create policy surveys_staff on public.surveys for all to authenticated
  using (public.is_staff(array['admin', 'researcher']::public.staff_role[]))
  with check (public.is_staff(array['admin', 'researcher']::public.staff_role[]));
create policy cells_staff on public.survey_quota_cells for all to authenticated
  using (public.is_staff(array['admin', 'researcher']::public.staff_role[]))
  with check (public.is_staff(array['admin', 'researcher']::public.staff_role[]));
create policy invitations_staff_read on public.survey_invitations for select to authenticated
  using (public.is_staff(array['admin', 'researcher', 'analyst']::public.staff_role[]));
create policy callbacks_staff_read on public.survey_callbacks for select to authenticated
  using (public.is_staff(array['admin', 'researcher']::public.staff_role[]));
create policy providers_staff on public.survey_providers for all to authenticated
  using (public.is_staff(array['admin']::public.staff_role[])) with check (public.is_staff(array['admin']::public.staff_role[]));
create policy benchmarks_staff on public.population_benchmarks for all to authenticated
  using (public.is_staff(array['admin', 'researcher', 'analyst']::public.staff_role[]))
  with check (public.is_staff(array['admin', 'researcher']::public.staff_role[]));
create policy settings_staff on public.app_settings for all to authenticated
  using (public.is_staff(array['admin']::public.staff_role[])) with check (public.is_staff(array['admin']::public.staff_role[]));
create policy settings_public_read on public.app_settings for select to anon, authenticated
  using (key like 'public.%');
create policy grants_staff_read on public.entitlement_grants for select to authenticated
  using (public.is_staff(array['admin', 'support']::public.staff_role[]));
create policy analytics_staff_read on public.analytics_events for select to authenticated
  using (public.is_staff(array['admin', 'analyst']::public.staff_role[]));
create policy audit_staff_read on public.audit_log for select to authenticated
  using (public.is_staff(array['admin']::public.staff_role[]));
create policy email_log_staff_read on public.email_log for select to authenticated
  using (public.is_staff(array['admin', 'support']::public.staff_role[]));
-- trial_claims, email_suppressions, rate_limits: no client policy at all
-- (service role / definer functions only).

-- ---------------------------------------------------------------- privileges
-- Table privileges (RLS above narrows rows further).
revoke all on all tables in schema public from anon, authenticated;
grant select on public.regions, public.regional_units to anon, authenticated;
grant select on public.app_settings to anon;
grant select, insert, update on public.profiles to authenticated;
grant select, insert, update, delete on public.panel_members, public.favorites, public.price_alerts to authenticated;
grant select, insert on public.consents to authenticated;
grant select on public.entitlement_grants, public.survey_invitations, public.surveys,
  public.premium_lists, public.price_points, public.staff, public.survey_callbacks,
  public.analytics_events, public.audit_log, public.email_log to authenticated;
grant insert, update, delete on public.staff, public.surveys, public.survey_quota_cells,
  public.survey_providers, public.population_benchmarks, public.app_settings to authenticated;
grant select on public.survey_quota_cells, public.survey_providers, public.population_benchmarks,
  public.app_settings to authenticated;
grant all on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;
grant usage on all sequences in schema public to authenticated;

-- Functions: nothing callable by default; then explicit grants.
revoke execute on all functions in schema public from public, anon, authenticated;
grant execute on function public.is_service(), public.is_premium(), public.my_premium_until(), public.is_staff(public.staff_role[]),
  public.current_consent(uuid, public.consent_purpose), public.staff_role_of(uuid) to authenticated;
grant execute on function public.my_invitation_event(bigint, text), public.delete_my_account(),
  public.invite_random(uuid, bigint, integer, integer) to authenticated;
grant execute on all functions in schema public to service_role;
