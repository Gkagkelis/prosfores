# Σχήμα βάσης

Πηγή αλήθειας: `supabase/migrations/0001_init.sql` και `0002_seed_geography.sql`.
Tests: `supabase/tests/` (τοπικός Postgres, **ποτέ** σε Supabase).

```bash
PGHOST=/path/to/socket PGPORT=5432 supabase/tests/run_local.sh
```

## Πίνακες

| Ομάδα | Πίνακας | Σημείωση |
|---|---|---|
| Γεωγραφία | `regions` (13, κωδικοί ISO 3166-2:GR A–M), `regional_units` (74) | Δημόσια ανάγνωση |
| Μέλη | `profiles` | Φύλο, ηλικιακή ομάδα, περιφέρεια, ΠΕ (trigger: η ΠΕ ανήκει στην περιφέρεια), 18+, UTM εγγραφής |
| | `panel_members` | Προαιρετικό, ξεχωριστό opt-in |
| | `consents` | Append-only: σκοπός, έκδοση κειμένου, πηγή, χρόνος |
| Premium | `entitlement_grants` | Append-only ledger (trial, survey_reward, admin, paid). Μοναδικό `idempotency_key`, ένα trial ανά χρήστη |
| | `trial_claims` | HMAC-SHA256 του email με pepper. Επιβιώνει της διαγραφής, ώστε να μη δοθεί δεύτερο trial |
| Έρευνες | `survey_providers`, `surveys`, `survey_quota_cells` | Το quota έχει `check (filled <= target)` |
| | `survey_invitations` | Ψευδώνυμο `respondent_id`, κατάσταση, λήξη. Ο `user_id` γίνεται null στη διαγραφή |
| | `survey_callbacks` | Κάθε callback. Μοναδικό `(provider, nonce)` για anti-replay |
| | `population_benchmarks` | Για το επίσημο αρχείο ΕΛΣΤΑΤ. **Κενός μέχρι να εισαχθεί** |
| Λειτουργίες | `favorites`, `price_alerts` | Μόνο για Premium (RLS) |
| | `premium_lists`, `price_points` | Γράφει το pipeline. Τα διαβάζουν μόνο τα Premium μέλη |
| Email | `email_suppressions` (hash), `email_log` (ιδεμποτενές κλειδί ανά βήμα) | |
| Πλατφόρμα | `app_settings` (`public.*` αναγνώσιμα), `analytics_events`, `rate_limits`, `audit_log` | |
| Staff | `staff` (admin / researcher / analyst / support) | Πρόσβαση μόνο με `aal2` (MFA) |

## Συναρτήσεις

| Συνάρτηση | Ποιος την καλεί | Τι εγγυάται |
|---|---|---|
| `is_premium()`, `my_premium_until()` | Μέλος | Μόνο τη δική του κατάσταση |
| `grant_days(uid, kind, days, key)` | Service role | Advisory lock ανά χρήστη, έναρξη από `max(now, τέλος Premium)`, ιδεμποτενής ανά `key` |
| `start_trial(uid, email)` | Service role | 7 ημέρες, μία φορά ανά λογαριασμό και ανά email |
| `record_survey_outcome(provider, nonce, respondent, outcome)` | Service role (μετά τον έλεγχο HMAC) | Anti-replay, έγκυρες μεταβάσεις, ατομικό quota, μία ανταμοιβή |
| `invite_random(survey, cell, n)` | Researcher/admin με MFA, service role | Τυχαία επιλογή, μόνο με opt-in και ισχύουσα συγκατάθεση, χωρίς επανάληψη |
| `my_invitation_event(id, 'open'/'decline')` | Μέλος | Μόνο για τη δική του, ενεργή πρόσκληση |
| `expire_invitations()` | Cron | |
| `lifecycle_due(at)` | Mailer (cron) | Ημέρα 3 / 5 / λήξη, μόνο με συγκατάθεση, ποτέ δεύτερη φορά |
| `delete_my_account()` | Μέλος | Διαγράφει τα προσωπικά στοιχεία. Οι ολοκληρώσεις μένουν μόνο ψευδώνυμες |
| `rate_limit_hit(bucket, window, max)` | API routes | |

## Δείκτες (KPI): ορισμοί παρονομαστών

| KPI | Αριθμητής | Παρονομαστής |
|---|---|---|
| Ποσοστό εγγραφής | Λογαριασμοί με επαληθευμένο email | Μοναδικοί επισκέπτες (`anon_id`) στην περίοδο |
| Opt-in πάνελ | Μέλη με ενεργό `panel` consent | Μέλη |
| Ποσοστό απόκρισης | `completed` | Προσκλήσεις που **στάλθηκαν** (όλες οι καταστάσεις εκτός από τις άκυρες) |
| Ολοκλήρωση από έναρξη | `completed` | `started` + όσες ολοκληρώθηκαν ή απορρίφθηκαν αφού ξεκίνησαν |
| Screen-out | `screened_out` | Όσοι ξεκίνησαν |
| Retention 30 ημερών | Μέλη με Premium ενεργό στη μέρα 30 | Μέλη της ίδιας κοόρτης εγγραφής |

## Μεταφορά στο Supabase

1. Δημιουργία έργου (EU), **μετά από έγκριση**.
2. `supabase db push` ή εφαρμογή των migrations με τη σειρά. Το `00_local_shim.sql` **δεν** εφαρμόζεται.
3. Ορισμός του `app.email_pepper` ως database setting από κρυφή τιμή, όχι στο repo:

   ```sql
   alter database postgres set app.email_pepper = '…';
   ```

4. Ενεργοποίηση MFA (TOTP) στο Auth. Οι λογαριασμοί staff δημιουργούνται με το χέρι.
