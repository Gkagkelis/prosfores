"""Regression tests for classification, validation, ranking and the
free/premium split. Run: python -m unittest discover -s tests -v"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import rank  # noqa: E402
import run  # noqa: E402
import validation  # noqa: E402
from categories import classify  # noqa: E402

# Titles that the substring matcher put in the wrong place (audit 2026-12-12).
CLASSIFY = {
    "Liberta - Maison MATI Καθρέπτης Τοίχου Φυσικός/Μαύρος": "Σπίτι & Κήπος",
    "Aπό 19,9€ για Θεραπευτικό Μασάζ, στο ''Elxis Spa'' (εντός Radisson Ξενοδοχείου)": "Υπηρεσίες & Μασάζ",
    "Full Body Relax Massage (60'), σε Prive Ατομική Καμπίνα, στο Γαλάτσι!": "Υπηρεσίες & Μασάζ",
    "38,90€ για ένα Ασύρματο Ηλεκτρικό Χορτοκοπτικό Μπαταρίας 21V": "Σπίτι & Κήπος",
    "Καθαρισμός δοντιών με μηχάνημα υπερήχων από Χειρουργό Οδοντίατρο": "Υπηρεσίες & Μασάζ",
    "Θεραπεία Botox μαλλιών για λείανση και ελαστικότητα": "Υπηρεσίες & Μασάζ",
    "Batman: Arkham Collection, 4 κορυφαία παιχνίδια, για ενεργοποίηση στο Steam (PC)": "Τεχνολογία & Ηλεκτρονικά",
    "Βαθύς Βιολογικός Καθαρισμός Αυτοκινήτου με Αφαίρεση Καθισμάτων": "Αυτοκίνητα & Μηχανές",
    "Γεύμα 2 Ατόμων με Ελεύθερη Επιλογή από μεσογειακά πιάτα": "Φαγητό",
    "Συντήρηση Κλιματιστικού Αυτοκινήτου με Συμπλήρωση Φρέον": "Αυτοκίνητα & Μηχανές",
    "Μπλέιζερ Σε Ισια Γραμμή Με Βάτες Kellys": "Άλλα",
    "ΣΚΑΛΝΤΑΓΚΕΡΙ ΠΛΕΖΑΝΤ ΟΙ ΔΙΧΩΣ ΠΡΟΣΩΠΟ": "Άλλα",
    "Παντόφλα Φλάτ Με Διάφανο Λουρί & Αλυσίδα": "Μόδα & Υπόδηση",
    "4* Neikos Mediterraneo Chalkidiki | Χανιώτη, Χαλκιδική": "Ταξίδια",
    "95€ από 900€ για Eκπαιδευτικό Σεμινάριο Εκμάθησης Νυχιών": "Υπηρεσίες & Μασάζ",
    "Pampers Premium Care πάνες Νο 4": "Βρέφη & Παιδιά",
    "Ελαιόλαδο Μινέρβα 1lt": "Σούπερ Μάρκετ",
}


class Classification(unittest.TestCase):
    def test_known_misfires(self):
        for title, want in CLASSIFY.items():
            with self.subTest(title=title):
                self.assertEqual(classify(title)[0], want)

    def test_source_category_keeps_main_but_refines_sub(self):
        self.assertEqual(classify("Χρυσό δαχτυλίδι", "kosmimata-rologia"), ("Μόδα & Υπόδηση", "Κοσμήματα & Ρολόγια"))
        self.assertEqual(classify("Σανδάλι με στρας", "moda")[0], "Μόδα & Υπόδηση")


class Validation(unittest.TestCase):
    def test_saving_and_drop_set_together(self):
        d = validation.clean({"price": 10.0, "old_price": 45.0, "category": "Τεχνολογία & Ηλεκτρονικά"})
        self.assertEqual((d["drop"], d["saving"]), (78, 35.0))

    def test_no_reference_price_means_no_saving(self):
        d = validation.clean({"price": 10.0, "old_price": None})
        self.assertIsNone(d["saving"])
        self.assertIsNone(d["drop"])

    def test_broken_prices_rejected(self):
        self.assertFalse(validation.sane({"price": 0.82, "old_price": 119999.76, "category": "Σπίτι & Κήπος"})[0])
        self.assertFalse(validation.sane({"price": 5.59, "old_price": 55.90, "category": "Σπίτι & Κήπος"})[0])


def _deal(i, cat, sub, drop, shop=None, **kw):
    d = {"id": f"d{i:03d}", "title": f"deal {i}", "category": cat, "subcategory": sub,
         "price": 10.0, "old_price": None, "drop": None, "saving": None, "shop": shop or f"shop{i}",
         "sources": ["S"], "source_count": 1, "votes": 0, "published": None, "expires": None}
    if drop:
        d["old_price"] = round(10.0 / (1 - drop / 100), 2)
        validation.clean(d)
        d["ref"] = "source"
    d.update(kw)
    return d


class Ranking(unittest.TestCase):
    now = datetime(2026, 12, 12, 12, tzinfo=rank.ATHENS)

    def test_top15_and_free_split(self):
        deals = [_deal(i, "Τεχνολογία & Ηλεκτρονικά", "Gaming", 20 + i) for i in range(20)]
        lists, shown, rejected, eligible, tree = rank.select_lists(deals, self.now)
        self.assertEqual(len(lists[0]["top"]), rank.TOP_N)
        by_id = {d["id"]: d for d in shown}
        public_lists, public = run.split_free(lists, by_id)
        self.assertEqual(len(public_lists[0]["top"]), rank.FREE_N)
        self.assertEqual(public_lists[0]["locked"], rank.TOP_N - rank.FREE_N)
        premium_ids = set(lists[0]["top"]) - set(public_lists[0]["top"]) - {i for s in public_lists[0]["subcategories"] for i in s["top"]}
        self.assertFalse(premium_ids & {d["id"] for d in public}, "a Premium deal leaked into the public file")

    def test_fewer_than_15_are_not_padded(self):
        deals = [_deal(i, "Φαγητό", "Εστιατόρια", 30) for i in range(3)]
        lists, *_ = rank.select_lists(deals, self.now)
        self.assertEqual(len(lists[0]["top"]), 3)

    def test_documented_deal_beats_bare_claim(self):
        bare = _deal(1, "Φαγητό", "Γενικά", 60, shop="")
        good = _deal(2, "Φαγητό", "Εστιατόρια", 50, source_count=2, sources=["A", "B"], expires="20/12/2026", seen_days=3, img="https://x/y.jpg")
        self.assertGreater(rank.score(good, self.now), rank.score(bare, self.now))

    def test_per_shop_cap(self):
        deals = [_deal(i, "Μόδα & Υπόδηση", "Γυναικεία", 50, shop="same") for i in range(10)]
        lists, *_ = rank.select_lists(deals, self.now)
        self.assertEqual(len(lists[0]["top"]), rank.PER_SHOP)


if __name__ == "__main__":
    unittest.main()
