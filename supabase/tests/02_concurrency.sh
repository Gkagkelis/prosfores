#!/usr/bin/env bash
# Concurrency test on a THROWAWAY local database (after 01_rules.sql setup).
# Usage: PSQL="psql -h HOST -p PORT -U postgres -d DB" ./02_concurrency.sh
set -euo pipefail
: "${PSQL:?set PSQL to a psql command for the throwaway database}"
q() { $PSQL -v ON_ERROR_STOP=1 -qAt -c "set app.email_pepper='local-test-pepper-not-a-secret'; $1"; }

q "insert into public.surveys (code,title,provider_code,entry_url_template,est_minutes,opens_at,closes_at,target_completes,status)
   values ('CC','Concurrency','internal','https://example.invalid/?r={respondent_id}',5,now()-interval '1 day',now()+interval '9 days',5,'live');
   insert into public.survey_quota_cells (survey_id, target) values ((select id from public.surveys where code='CC'), 5);" >/dev/null
for i in $(seq 1 40); do
  q "with u as (insert into auth.users(email) values ('cc$i@test.invalid') returning id),
          p as (insert into public.profiles (user_id,gender,age_group,region_code,regional_unit_id,adult_confirmed_at)
                select id,'female','25-34','B',(select id from public.regional_units where name='Θεσσαλονίκη'),now() from u returning user_id)
     insert into public.survey_invitations (survey_id,user_id,quota_cell_id,expires_at)
     select (select id from public.surveys where code='CC'), user_id,
            (select c.id from public.survey_quota_cells c join public.surveys s on s.id=c.survey_id where s.code='CC'), now()+interval '7 days' from p" >/dev/null
done
# 40 completions at once into a cell with room for 5; each also sent twice (replay).
for r in $(q "select respondent_id from public.survey_invitations i join public.surveys s on s.id=i.survey_id where s.code='CC'"); do
  q "select public.record_survey_outcome('internal','cc-$r','$r','complete')" >/dev/null &
  q "select public.record_survey_outcome('internal','cc-$r','$r','complete')" >/dev/null &
done
wait
read -r filled completed over rewards < <(q "select (select filled from public.survey_quota_cells c join public.surveys s on s.id=c.survey_id where s.code='CC'),
  (select count(*) filter (where state='completed') from public.survey_invitations i join public.surveys s on s.id=i.survey_id where s.code='CC'),
  (select count(*) filter (where state='over_quota') from public.survey_invitations i join public.surveys s on s.id=i.survey_id where s.code='CC'),
  (select count(*) from public.entitlement_grants where reason='CC')" | tr '|' ' ')
echo "quota: filled=$filled completed=$completed over_quota=$over rewards=$rewards"
[[ $filled == 5 && $completed == 5 && $over == 35 && $rewards == 5 ]] || { echo "FAIL: quota race"; exit 1; }

# 12 different rewards for one member at the same moment must stack end to end.
q "insert into auth.users(email) values ('stackrace@test.invalid')" >/dev/null
U=$(q "select id from auth.users where email='stackrace@test.invalid'")
for i in $(seq 1 12); do q "select public.grant_days('$U','survey_reward',30,'race-$i','race')" >/dev/null & done
# and the same key 8 times at once must produce one grant
for i in $(seq 1 8); do q "select public.grant_days('$U','admin',10,'same-key','race')" >/dev/null & done
wait
read -r n span overlaps < <(q "select count(*), extract(day from max(ends_at)-min(starts_at))::int,
  (select count(*) from public.entitlement_grants a join public.entitlement_grants b
     on a.user_id=b.user_id and a.id<b.id and a.starts_at<b.ends_at and b.starts_at<a.ends_at where a.user_id='$U')
  from public.entitlement_grants where user_id='$U'" | tr '|' ' ')
echo "stacking: grants=$n span_days=$span overlaps=$overlaps"
[[ $n == 13 && $span == 370 && $overlaps == 0 ]] || { echo "FAIL: stacking race"; exit 1; }
echo "CONCURRENCY TESTS PASSED"
