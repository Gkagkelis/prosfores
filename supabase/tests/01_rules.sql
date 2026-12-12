-- Rule tests for 0001_init.sql. Run on a THROWAWAY local database:
--   psql -v ON_ERROR_STOP=1 -f 00_local_shim.sql -f ../migrations/0001_init.sql \
--        -f ../migrations/0002_seed_geography.sql -f 01_rules.sql
-- Every check raises on failure; the last line prints ALL RULE TESTS PASSED.
\set QUIET on
set app.email_pepper = 'local-test-pepper-not-a-secret';
create schema testkit;
grant usage on schema testkit to anon, authenticated;
alter default privileges in schema testkit grant execute on functions to anon, authenticated;

-- helpers ---------------------------------------------------------------
create or replace function testkit.as_user(uid uuid, aal text default 'aal1') returns void language sql as $$
  select set_config('request.jwt.claims', json_build_object('sub', uid, 'role', 'authenticated', 'aal', aal)::text, false) $$;
create or replace function testkit.as_service() returns void language sql as $$
  select set_config('request.jwt.claims', '{"role":"service_role"}', false) $$;
create or replace function testkit.mk(email text, g public.gender default 'female', a public.age_group default '35-44',
                                      r text default 'I', unit text default 'Πειραιάς') returns uuid language plpgsql as $$
declare u uuid;
begin
  insert into auth.users (email) values (email) returning id into u;
  insert into public.profiles (user_id, gender, age_group, region_code, regional_unit_id, adult_confirmed_at)
  values (u, g, a, r, (select id from public.regional_units where region_code = r and name = unit), now());
  return u;
end $$;

-- 1. region / regional unit consistency --------------------------------
do $$ begin
  begin
    perform testkit.mk('bad-unit@test.invalid', r => 'M', unit => 'Πειραιάς');
    raise exception 'FAIL: unit from another region accepted';
  exception when others then
    if sqlerrm like 'FAIL:%' then raise; end if;
  end;
end $$;

-- 2. trial: 7 days, once per account, idempotent -----------------------
do $$
declare u uuid := testkit.mk('t1@test.invalid'); g1 public.entitlement_grants; g2 public.entitlement_grants;
begin
  g1 := public.start_trial(u, 't1@test.invalid');
  g2 := public.start_trial(u, 'T1@test.invalid ');
  assert g1.id = g2.id, 'FAIL: second trial call created a new grant';
  assert g1.ends_at - g1.starts_at = interval '7 days', 'FAIL: trial is not 7 days';
  assert (select count(*) from public.entitlement_grants where user_id = u) = 1, 'FAIL: more than one grant';
  assert public.premium_until(u) > now() + interval '6 days', 'FAIL: not premium after trial';
end $$;

-- 3. trial once per e-mail, even after account deletion ----------------
do $$
declare u uuid := (select id from auth.users where email = 't1@test.invalid'); u2 uuid;
begin
  perform testkit.as_user(u);
  perform public.delete_my_account();
  perform set_config('request.jwt.claims', '', false);
  assert not exists (select 1 from public.profiles where user_id = u), 'FAIL: profile survived deletion';
  assert not exists (select 1 from public.entitlement_grants where user_id = u), 'FAIL: grants survived deletion';
  u2 := testkit.mk('t1@test.invalid');
  begin
    perform public.start_trial(u2, 't1@test.invalid');
    raise exception 'FAIL: second trial for the same e-mail';
  exception when others then
    if sqlerrm not like 'trial already used%' then raise; end if;
  end;
  assert not exists (select 1 from public.trial_claims where encode(email_hash, 'escape') like '%t1@%'),
    'FAIL: e-mail stored in clear';
end $$;

-- survey fixture ----------------------------------------------------------
insert into public.survey_providers (code, name, callback_secret_env) values ('internal', 'Internal', 'SURVEY_INTERNAL_SECRET');
insert into public.surveys (code, title, provider_code, entry_url_template, est_minutes, opens_at, closes_at, target_completes, status)
values ('S1', 'Δοκιμαστική έρευνα', 'internal', 'https://example.invalid/s?r={respondent_id}', 10,
        now() - interval '1 day', now() + interval '30 days', 100, 'live');
insert into public.survey_quota_cells (survey_id, gender, target)
values ((select id from public.surveys where code = 'S1'), 'female', 1),
       ((select id from public.surveys where code = 'S1'), 'male', 5);

-- 4. day stacking + idempotent reward + anti-replay ---------------------
do $$
declare u uuid := testkit.mk('stack@test.invalid'); s uuid := (select id from public.surveys where code = 'S1');
        trial_end timestamptz; r uuid; res text;
begin
  perform public.start_trial(u, 'stack@test.invalid');
  trial_end := public.premium_until(u);
  insert into public.survey_invitations (survey_id, user_id, quota_cell_id, expires_at)
  values (s, u, public.cell_for(s, u), now() + interval '14 days') returning respondent_id into r;
  res := public.record_survey_outcome('internal', 'nonce-1', r, 'complete');
  assert res = 'applied:completed', 'FAIL: first completion: ' || res;
  assert public.premium_until(u) = trial_end + interval '30 days', 'FAIL: 30 days not stacked on remaining trial';
  assert public.record_survey_outcome('internal', 'nonce-1', r, 'complete') = 'duplicate', 'FAIL: replayed nonce accepted';
  assert public.record_survey_outcome('internal', 'nonce-2', r, 'complete') = 'already_final', 'FAIL: second completion accepted';
  assert (select count(*) from public.entitlement_grants where user_id = u and kind = 'survey_reward') = 1,
    'FAIL: reward granted more than once';
  assert public.premium_until(u) = trial_end + interval '30 days', 'FAIL: premium end moved on replay';
  assert (select filled from public.survey_quota_cells where id = public.cell_for(s, u)) = 1, 'FAIL: quota not counted once';
end $$;

-- 5. expired member: reward counts from now ------------------------------
do $$
declare u uuid := testkit.mk('expired@test.invalid', g => 'male'); s uuid := (select id from public.surveys where code = 'S1'); r uuid;
begin
  insert into public.entitlement_grants (user_id, kind, starts_at, ends_at, idempotency_key)
  values (u, 'trial', now() - interval '20 days', now() - interval '13 days', 'trial:' || u);
  insert into public.trial_claims (email_hash) values (extensions.hmac('expired@test.invalid', current_setting('app.email_pepper'), 'sha256'));
  assert not public.premium_until(u) > now(), 'FAIL: expired member counted as premium';
  insert into public.survey_invitations (survey_id, user_id, quota_cell_id, expires_at)
  values (s, u, public.cell_for(s, u), now() + interval '14 days') returning respondent_id into r;
  perform public.record_survey_outcome('internal', 'nonce-3', r, 'complete');
  assert public.premium_until(u) between now() + interval '29 days 23 hours' and now() + interval '30 days 1 minute',
    'FAIL: expired member reward not counted from now';
end $$;

-- 6. full quota cell → over_quota, no reward -----------------------------
do $$
declare u uuid := testkit.mk('late@test.invalid'); s uuid := (select id from public.surveys where code = 'S1'); r uuid; res text;
begin
  insert into public.survey_invitations (survey_id, user_id, quota_cell_id, expires_at)
  values (s, u, public.cell_for(s, u), now() + interval '14 days') returning respondent_id into r;
  res := public.record_survey_outcome('internal', 'nonce-4', r, 'complete');
  assert res = 'applied:over_quota', 'FAIL: full cell still completed: ' || res;
  assert not exists (select 1 from public.entitlement_grants where user_id = u), 'FAIL: over-quota rewarded';
  assert public.record_survey_outcome('internal', 'nonce-5', gen_random_uuid(), 'complete') = 'unknown_respondent',
    'FAIL: unknown respondent accepted';
end $$;

-- 7. RLS: own rows only, premium data gated, anon sees nothing private ---
insert into public.premium_lists (list_date, list_key, rank, deal) values (current_date, 'all', 6, '{"title":"premium deal"}');
do $$
declare a uuid := (select id from auth.users where email = 'stack@test.invalid');
        b uuid := testkit.mk('free@test.invalid');
        n int;
begin
  perform testkit.as_user(a);
  set local role authenticated;
  select count(*) into n from public.profiles;            assert n = 1, 'FAIL: member sees other profiles: ' || n;
  select count(*) into n from public.premium_lists;       assert n = 1, 'FAIL: premium member cannot read premium list';
  select count(*) into n from public.entitlement_grants;  assert n = 2, 'FAIL: member does not see own grants';
  reset role;
  perform testkit.as_user(b);
  set local role authenticated;
  select count(*) into n from public.premium_lists;       assert n = 0, 'FAIL: free member reads premium list';
  begin
    perform 1 from public.trial_claims limit 1;
    raise exception 'FAIL: trial_claims readable';
  exception when insufficient_privilege then null;
  end;
  begin
    insert into public.entitlement_grants (user_id, kind, starts_at, ends_at, idempotency_key)
    values (b, 'admin', now(), now() + interval '1 year', 'self-grant');
    raise exception 'FAIL: member inserted own grant';
  exception when insufficient_privilege then null;
  end;
  begin
    perform public.grant_days(b, 'admin', 365, 'self-grant-2');
    raise exception 'FAIL: member called grant_days';
  exception when insufficient_privilege then null;
  end;
  begin
    perform public.record_survey_outcome('internal', 'forged', gen_random_uuid(), 'complete');
    raise exception 'FAIL: member called the completion callback';
  exception when insufficient_privilege then null;
  end;
  reset role;
  set local role anon;
  begin
    perform 1 from public.profiles limit 1;
    raise exception 'FAIL: anon reads profiles';
  exception when insufficient_privilege then null;
  end;
  select count(*) into n from public.regional_units;      assert n = 74, 'FAIL: anon cannot read regional units';
  reset role;
end $$;

-- 8. staff access needs MFA (aal2) ---------------------------------------
do $$
declare s uuid := testkit.mk('researcher@test.invalid'); n int;
begin
  insert into public.staff (user_id, role) values (s, 'researcher');
  perform testkit.as_user(s, 'aal1');
  set local role authenticated;
  select count(*) into n from public.profiles;  assert n = 1, 'FAIL: staff without MFA reads all profiles';
  reset role;
  perform testkit.as_user(s, 'aal2');
  set local role authenticated;
  select count(*) into n from public.profiles;  assert n > 3, 'FAIL: staff with MFA cannot read profiles';
  select count(*) into n from public.audit_log; assert n = 0, 'FAIL: researcher reads admin audit log';
  reset role;
end $$;

-- 9. random selection respects panel opt-in, consent and the cell --------
do $$
declare s uuid := (select id from public.surveys where code = 'S1');
        cell bigint := (select id from public.survey_quota_cells where survey_id = s and gender = 'male');
        u uuid; made int; i int;
begin
  for i in 1..6 loop
    u := testkit.mk('m' || i || '@test.invalid', g => 'male');
    if i <= 4 then insert into public.panel_members (user_id) values (u); end if;
    if i <= 3 then insert into public.consents (user_id, purpose, granted, text_version, source) values (u, 'panel', true, 'v1', 'signup'); end if;
  end loop;
  -- m4 opted in but then withdrew consent
  u := (select id from auth.users where email = 'm4@test.invalid');
  insert into public.consents (user_id, purpose, granted, text_version, source) values (u, 'panel', true, 'v1', 'signup');
  insert into public.consents (user_id, purpose, granted, text_version, source) values (u, 'panel', false, 'v1', 'settings');
  perform testkit.as_service();
  made := public.invite_random(s, cell, 10);
  assert made = 3, 'FAIL: invited ' || made || ' instead of the 3 consenting male panel members';
  made := public.invite_random(s, cell, 10);
  assert made = 0, 'FAIL: re-invited the same members';
  perform testkit.as_user((select id from auth.users where email = 'free@test.invalid'), 'aal2');
  begin
    perform public.invite_random(s, cell, 1);
    raise exception 'FAIL: non-staff invited panel members';
  exception when others then
    if sqlerrm like 'FAIL:%' then raise; end if;
  end;
end $$;

-- 10. lifecycle: day-3 invite due once, consent required -----------------
do $$
declare u uuid := testkit.mk('life@test.invalid'); g public.entitlement_grants; n int;
begin
  g := public.start_trial(u, 'life@test.invalid');
  select count(*) into n from public.lifecycle_due(g.starts_at + interval '73 hours') d where d.user_id = u;
  assert n = 0, 'FAIL: lifecycle e-mail without consent';
  insert into public.consents (user_id, purpose, granted, text_version, source) values (u, 'email_lifecycle', true, 'v1', 'signup');
  select count(*) into n from public.lifecycle_due(g.starts_at + interval '73 hours') d where d.user_id = u and d.step = 'day3_invite';
  assert n = 1, 'FAIL: day-3 invite not due';
  insert into public.email_log (user_id, template, idempotency_key) values (u, 'day3_invite', 'day3_invite:' || u);
  select count(*) into n from public.lifecycle_due(g.starts_at + interval '73 hours') d where d.user_id = u;
  assert n = 0, 'FAIL: day-3 invite due twice';
  select count(*) into n from public.lifecycle_due(g.starts_at + interval '121 hours') d where d.user_id = u and d.step = 'day5_reminder';
  assert n = 1, 'FAIL: day-5 reminder not due';
end $$;

-- 11. invitation expiry ---------------------------------------------------
do $$
declare n int;
begin
  update public.survey_invitations set expires_at = now() - interval '1 minute' where state = 'invited';
  n := public.expire_invitations();
  assert n >= 3, 'FAIL: invitations not expired: ' || n;
end $$;

\echo ALL RULE TESTS PASSED
