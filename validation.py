"""Price sanity checks, run on every deal BEFORE merge, and the one place
where `drop` is computed.

  sane(deal)  -> (True, "") or (False, reason)
  clean(deal) -> sets price/old_price/drop; drop is an integer percent, so the
                 card badge and the `why` line print exactly the same number.
"""

from __future__ import annotations

import math

from categories import MAIN_ORDER

ABSURD_OLD = 10000      # old price above this + a cheap new price = parsing/source error
MAX_DROP = 90           # cap: a larger drop is shown as -90%
DECIMAL_TOL = 0.005     # old/price within 0.5% of 10, 100 or 1000 = a misplaced decimal point

# Maximum old/price ratio per category. 30 => up to -96.7%, 12 => up to -91.7%,
# 8 => up to -87.5%, 4 => up to -75%.
LIMITS = {
    "Τεχνολογία & Ηλεκτρονικά": 12,
    "Μόδα & Υπόδηση": 10,
    "Καλλυντικά & Περιποίηση": 8,
    "Υγεία & Φαρμακείο": 10,
    "Σούπερ Μάρκετ": 4,
    "Βρέφη & Παιδιά": 8,
    "Αθλητισμός & Γυμναστική": 8,
    "Σπίτι & Κήπος": 8,
    "Ταξίδια": 8,
    "Αυτοκίνητα & Μηχανές": 8,
    "Υπηρεσίες & Μασάζ": 30,
    "Φαγητό": 12,
}
DEFAULT_LIMIT = 10      # "Άλλα"

# A renamed category would silently fall back to DEFAULT_LIMIT: refuse to start instead.
if set(LIMITS) != set(MAIN_ORDER):
    raise RuntimeError(
        "validation.LIMITS does not match categories.MAIN_ORDER: "
        f"missing {sorted(set(MAIN_ORDER) - set(LIMITS))}, unknown {sorted(set(LIMITS) - set(MAIN_ORDER))}"
    )


def _num(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def drop_of(price: float, old: float) -> int:
    """Integer percent, half rounded up, capped at MAX_DROP."""
    return min(MAX_DROP, int((old - price) / old * 100 + 0.5))


def sane(deal: dict) -> tuple[bool, str]:
    price = _num(deal.get("price"))
    old = _num(deal.get("old_price"))
    if price is None or price <= 0:
        return False, "χωρίς τιμή ή τιμή ≤ 0"
    if old is None:
        return True, ""
    if old <= price:
        return False, "παλιά τιμή ≤ νέα"
    if old > ABSURD_OLD and price < old / 50:
        return False, f"παλιά τιμή > {ABSURD_OLD} με φθηνή νέα"
    ratio = old / price
    for power in (10, 100, 1000):
        if abs(ratio / power - 1) <= DECIMAL_TOL:
            return False, f"δεκαδικό λάθος (παλιά = νέα × {power})"
    limit = LIMITS.get(deal.get("category"), DEFAULT_LIMIT)
    if ratio > limit:
        return False, "αναλογία παλιά/νέα πάνω από το όριο της κατηγορίας"
    return True, ""


def clean(deal: dict) -> dict:
    """Call only on a deal that passed sane(). The only place drop and saving
    (old - price, in euros) are set."""
    price = _num(deal.get("price"))
    old = _num(deal.get("old_price"))
    deal["price"] = price
    if old is None or price is None or old <= price:
        deal["old_price"] = None
        deal["drop"] = None
        deal["saving"] = None
    else:
        deal["old_price"] = old
        deal["drop"] = drop_of(price, old)
        deal["saving"] = round(old - price, 2)
    return deal
