# Αρχιτεκτονική

```
                 10:00 UTC καθημερινά
GitHub Actions ──────────────────────────▶ run.py (Python 3.12, httpx + selectolax)
   │                                          │ robots.txt, 1 αίτημα/δευτ., ειλικρινές UA
   │                                          ▼
   │                         validation → dedupe → categories → rank
   │                                          │
   │               ┌──────────────────────────┼────────────────────────────┐
   │               ▼                          ▼                            ▼
   │      data/deals.json (5 ανά λίστα)   data/status.json       [Φάση 3] Supabase
   │      data/tree.json (μόνο αριθμοί)   (πηγές, κενά)          premium_lists, price_points
   │               │ git push main                                 (service role)
   ▼               ▼                                                       ▲
Vercel (στατικό) ── index.html + assets/app.js ── [Φάση 3] API routes ─────┘
                                                    │  OTP/magic link (Supabase Auth)
                                                    │  survey callback (HMAC)
                                                    ▼
                                               Resend (email)   Stripe (Φάση 7)
```

## Συστατικά

| Συστατικό | Ρόλος | Κατάσταση |
|---|---|---|
| `sources/*.py` | Ένα module ανά πηγή. Κάθε module επιστρέφει dicts με το ιερό σχήμα | Λειτουργεί |
| `http_client.py` | Έλεγχος robots.txt, ρυθμός αιτημάτων, UA με στοιχεία επικοινωνίας (`PROSFORES_CONTACT`) | Λειτουργεί |
| `validation.py` | Απόρριψη χαλασμένων τιμών, υπολογισμός `drop` / `saving` | Λειτουργεί |
| `categories.py` | 12 κύριες κατηγορίες και υποκατηγορίες, ταξινόμηση v2 | Λειτουργεί |
| `rank.py` | Βαθμολογία, αξιοπιστία, Top 15, όριο 4 ανά κατάστημα | Λειτουργεί |
| `run.py` | Ενορχήστρωση, ιστορικό, διαχωρισμός free/premium, status | Λειτουργεί |
| `index.html`, `assets/` | Vanilla JS, χωρίς build. Hash router | Λειτουργεί |
| `supabase/migrations` | Σχήμα, RLS, συναρτήσεις κανόνων | Ελεγμένο τοπικά |
| API routes (Vercel Functions) | Εγγραφή, έναρξη trial, callback ερευνών, Premium λίστες | Δεν υπάρχουν ακόμη (Φάση 3) |

## Γιατί έτσι

- **Χωρίς rewrite.** Το Python pipeline δουλεύει και μένει όπως είναι. Ο στατικός ιστότοπος συνεχίζει να εξυπηρετεί το δωρεάν περιεχόμενο χωρίς server.
- **Premium στη βάση.** Ό,τι είναι Premium διαβάζεται μόνο μέσα από RLS (`is_premium()`), με το JWT του μέλους. Αν ο browser «παραβιάσει» το UI, δεν παίρνει δεδομένα.
- **Λογική ανταμοιβών μέσα στο Postgres.** Οι κανόνες (μία φορά, στοίβαξη, quota) είναι συναρτήσεις SECURITY DEFINER με κλειδώματα και μοναδικά κλειδιά. Έτσι δεν εξαρτώνται από το αν ένας API server θα κάνει retry.
- **Τα secrets ποτέ στη βάση ή στο repo.** Το HMAC secret του callback και το pepper των email ζουν στις κρυπτογραφημένες μεταβλητές του Vercel/Supabase. Ο πίνακας `survey_providers` κρατά μόνο το *όνομα* της μεταβλητής.

## Ροή εγγραφής (Φάση 3, σχέδιο)

1. Μία οθόνη: φύλο, ηλικιακή ομάδα (ή «Δεν επιθυμώ να απαντήσω»), περιφέρεια, ΠΕ (από `data/regions.json`), email, επιβεβαίωση 18+, προαιρετικό και ξεχωριστό opt-in στο πάνελ.
2. Supabase Auth στέλνει OTP / magic link.
3. Μετά την επαλήθευση, ένα API route (service role) γράφει `profiles` και `consents`, και καλεί `start_trial(uid, email)`.
4. Ο browser ρωτά `is_premium()` / `my_premium_until()`. Το UI απλώς ακολουθεί την απάντηση.

## Ροή έρευνας

1. `invite_random(survey, cell, n)` (researcher με MFA ή service role).
2. Το μέλος βλέπει την πρόσκληση και ανοίγει το `entry_url_template` με **ψευδώνυμο** `respondent_id`.
3. Ο πάροχος καλεί το API route με υπογραφή HMAC και nonce. Το route ελέγχει την υπογραφή και καλεί `record_survey_outcome(...)`.
4. Η βάση καταναλώνει το nonce, ελέγχει τη μετάβαση και το quota, και αποδίδει +30 ημέρες μία φορά.
