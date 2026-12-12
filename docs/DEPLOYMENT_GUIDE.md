# Οδηγός ανάπτυξης

## Σημερινή εγκατάσταση

| | |
|---|---|
| Repository | `Gkagkelis/prosfores` (δημόσιο) |
| Παραγωγή | Κλάδος `main` → Vercel project `prosfores-gr` → https://prosfores-gr.vercel.app |
| Ανάπτυξη | Κλάδος `dev` → preview deployments (μπορεί να ζητούν σύνδεση Vercel) |
| Αντίγραφο ασφαλείας | Κλάδος `backup-pre-premium` = main πριν από το Premium (a9b80e2) |
| Καθημερινή ενημέρωση | `.github/workflows/daily.yml` στις 10:00 UTC. Γράφει `data/*` στο main, και το Vercel αναπτύσσει αυτόματα |
| Ρυθμίσεις Vercel | Χωρίς framework, χωρίς build, output `.`. Το `.vercelignore` κρατά έξω κώδικα, SQL, docs και ιστορικό |

## Προώθηση dev → main

1. Όλα τα tests πράσινα, δύο φορές (δες [TESTING_CHECKLIST.md](TESTING_CHECKLIST.md)).
2. Έλεγχος του preview deployment του `dev`.
3. Merge του `dev` στο `main`, μόνο με έγκριση του ιδιοκτήτη.
4. Επιβεβαίωση ότι το production deployment είναι READY. Ακολουθεί ο χειροκίνητος έλεγχος.

Προσοχή: το daily workflow γράφει στο `main`. Πριν από το merge γίνεται
`git pull` του main, ώστε να μη χαθούν τα δεδομένα της ημέρας.

## Επαναφορά

- **Γρήγορα:** στο Vercel, «Promote» σε προηγούμενο production deployment (Instant Rollback).
- **Κώδικας:** revert του merge commit στο main, ή reset του main στον `backup-pre-premium`. Το δεύτερο θέλει force push και έγκριση.
- **Βάση (Φάση 3+):** τα migrations είναι μόνο προσθετικά. Η επαναφορά γίνεται με νέο migration, όχι με drop. Πριν από κάθε migration σε παραγωγή παίρνουμε αντίγραφο (point-in-time recovery του Supabase).

## Παλιό project

Το Vercel project `prosfores` (prosfores-snowy.vercel.app) είναι ακόμη
συνδεδεμένο με το repo signalyth και σερβίρει την παλιά έκδοση. Η διαγραφή
του γίνεται μόνο από τον ιδιοκτήτη, μέσα από το dashboard του Vercel.

## Domain και email

- Καμία αλλαγή DNS χωρίς έγκριση.
- Για αποστολή από δικό μας domain, ο Resend θα δώσει εγγραφές SPF, DKIM και DMARC. Αυτές καταγράφονται εδώ πριν προστεθούν.
- Αρχική πολιτική DMARC: `p=none` με αναφορές. Αυστηροποίηση μετά από 2 εβδομάδες χωρίς αποτυχίες.

## Εμπορική χρήση

Το Vercel Hobby επιτρέπεται μόνο για μη εμπορική χρήση. Πριν από το Premium
επί πληρωμή, ή οποιαδήποτε εμπορική αξιοποίηση του πάνελ, χρειάζεται Vercel
Pro. Αυτή είναι επιχειρηματική απόφαση του ιδιοκτήτη.
