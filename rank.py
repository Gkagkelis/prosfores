"""Clean -> fingerprint -> merge -> score -> top 15 per (sub)category -> why.

See README for the formulas.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import validation
from categories import MAIN_ORDER as CATEGORY_ORDER, build_tree

ATHENS = ZoneInfo("Europe/Athens")

TOP_N = 15         # per category and per subcategory (fewer when fewer qualify)
FREE_N = 5         # of those, published openly; the rest are Premium
PER_SHOP = 4       # per list (was 2 of 7; keeps 15-long lists from one shop)
MIN_DROP = 15.0
MIN_SOURCES = 2
# Vehicle discounts are a few thousand euros on 20-30k: 10% is a big offer.
MIN_DROP_BY_CATEGORY = {"Αυτοκίνητα & Μηχανές": 5.0}

STOPWORDS = {
    "προσφορα", "εκπτωση", "μονο", "δωρο", "δωρεαν", "απο", "με", "σε", "για",
    "και", "το", "τη", "την", "τα", "τον", "τησ", "των", "ολα", "ολεσ", "νεα",
    "σημερα", "τωρα", "τιμη", "αγορα", "παρε", "δεσ", "εωσ", "extra",
}

_AMOUNT_RE = re.compile(
    r"[-+]?\d+(?:[.,]\d+)*\s*(?:€|ευρω|euro|eur|%)"  # 9,99€  50%  38 ευρω
    r"|€\s*\d+(?:[.,]\d+)*",                          # €9,99
    re.IGNORECASE,
)
_NON_WORD_RE = re.compile(r"[^0-9a-zα-ω]+")


# -- Step 1: text cleaning --------------------------------------------------
def strip_accents(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


# Latin look-alikes typed inside Greek words ("KAΛΟΚΑΙΡΙΝΕΣ", "Moναδικές").
_HOMOGLYPHS = str.maketrans("abekmhnoptxyiv", "αβεκμηνορτχυιν")
_MIXED_WORD_RE = re.compile(r"[a-zα-ω]+")


def _fix_mixed(word: re.Match) -> str:
    w = word.group(0)
    if re.search(r"[α-ω]", w) and re.search(r"[a-z]", w):
        return w.translate(_HOMOGLYPHS)
    return w


def base_normalize(text: str | None) -> str:
    """Accent-free, lowercase, final sigma folded, Latin look-alikes inside
    Greek words replaced."""
    s = strip_accents(text or "").lower().replace("ς", "σ")
    return _MIXED_WORD_RE.sub(_fix_mixed, s)


def clean_text(text: str | None) -> str:
    s = base_normalize(text)
    s = _AMOUNT_RE.sub(" ", s)
    s = _NON_WORD_RE.sub(" ", s)
    return " ".join(w for w in s.split() if w not in STOPWORDS)


# -- Step 2: fingerprint ----------------------------------------------------
def normalize_shop(shop: str | None) -> str:
    s = base_normalize(shop).strip()
    s = re.sub(r"^(https?://)?(www\.)?", "", s)
    s = re.sub(r"\.(gr|com|eu|net|org)\b.*$", "", s)
    return _NON_WORD_RE.sub("", s)


# Words that say how a deal is delivered, not what it is (stems compared too,
# so "Παραλαβής" is ignored like "παραλαβή").
IGNORE = {"απο", "για", "με", "στο", "στη", "σε", "παραλαβη", "δυνατοτητα",
          "πανελλαδικησ", "αποστολησ", "χωρο", "σασ"}
KEY_TOKENS = 5
STEM = 6  # Greek inflection lives in the ending: compare the first 6 letters


def _stem(word: str) -> str:
    return word[:STEM]


_IGNORE_STEMS = {_stem(w) for w in IGNORE if len(w) >= STEM}


def key_tokens(title: str) -> list[str]:
    """The KEY_TOKENS longest words of the title, as stems, sorted."""
    longest: dict[str, int] = {}
    for w in clean_text(title).split():
        if len(w) <= 2 or w in IGNORE or _stem(w) in _IGNORE_STEMS:
            continue
        st = _stem(w)
        longest[st] = max(longest.get(st, 0), len(w))
    ranked = sorted(longest, key=lambda st: (-longest[st], st))[:KEY_TOKENS]
    return sorted(ranked)


def fingerprint(title: str, shop: str | None) -> str:
    key = " ".join(key_tokens(title)) + "|" + normalize_shop(shop)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


# -- Step 3: merge ----------------------------------------------------------
FUZZY_SHARED = 3  # cross-site: same price and at least 3 of the 5 key words


def _same_offer(a: list[dict], b: list[dict]) -> bool:
    """Two fingerprint groups from DIFFERENT sites describing one offer:
    same price (and same old price when both give one), compatible shop
    (one site may not name it), and at least FUZZY_SHARED key words in common."""
    da, db = a[0], b[0]
    if {s for d in a for s in d["sources"]} & {s for d in b for s in d["sources"]}:
        return False
    if da.get("price") is None or abs(da["price"] - (db.get("price") or -1)) > 0.01:
        return False
    if da.get("old_price") and db.get("old_price") and abs(da["old_price"] - db["old_price"]) > 0.01:
        return False
    sa, sb = normalize_shop(da.get("shop")), normalize_shop(db.get("shop"))
    if sa and sb and sa != sb:
        return False
    return len(set(key_tokens(da["title"])) & set(key_tokens(db["title"]))) >= FUZZY_SHARED


def _union_cross_site(groups: list[list[dict]]) -> list[list[dict]]:
    by_price: dict[float, list[int]] = {}
    for i, g in enumerate(groups):
        if g[0].get("price") is not None:
            by_price.setdefault(round(g[0]["price"], 2), []).append(i)
    parent = list(range(len(groups)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for idx in by_price.values():
        for x, i in enumerate(idx):
            for j in idx[x + 1:]:
                ri, rj = root(i), root(j)
                if ri != rj and _same_offer(groups[ri], groups[rj]):
                    parent[max(ri, rj)] = min(ri, rj)
                    groups[min(ri, rj)] = groups[min(ri, rj)] + groups[max(ri, rj)]
    return [g for i, g in enumerate(groups) if root(i) == i]


def merge(deals: list[dict]) -> list[dict]:
    """Deals must already be validated (validation.sane + clean)."""
    by_id: dict[str, list[dict]] = {}
    for d in deals:
        by_id.setdefault(d["id"], []).append(d)
    groups = _union_cross_site(list(by_id.values()))

    merged = []
    for group in groups:
        # max() keeps the first of equal keys, i.e. the higher-priority source
        best = max(group, key=lambda d: (d.get("drop") or 0, d.get("votes") or 0))
        out = dict(best)
        sources: list[str] = []
        for d in group:
            for s in d.get("sources", []):
                if s not in sources:
                    sources.append(s)
        # price and old price always come from ONE record, so the drop matches both
        with_old = [d for d in group if d.get("old_price") is not None]
        pair = min(with_old or group, key=lambda d: d["price"])
        out.update(
            id=group[0]["id"],
            shop=best.get("shop") or next((d["shop"] for d in group if d.get("shop")), ""),
            sources=sources,
            source_count=len(sources),
            votes=max((d.get("votes") or 0) for d in group),
            price=pair["price"],
            old_price=pair.get("old_price"),
            expires=next((d["expires"] for d in group if d.get("expires")), None),
            published=best.get("published") or next((d["published"] for d in group if d.get("published")), None),
        )
        merged.append(validation.clean(out))
    return merged


# -- Step 4: score ----------------------------------------------------------
def parse_expires(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d/%m/%Y").date()
    except ValueError:
        return None


def days_left(deal: dict, today: date) -> int | None:
    exp = parse_expires(deal.get("expires"))
    return None if exp is None else (exp - today).days


def hours_since(published: str | None, now: datetime) -> float | None:
    if not published:
        return None
    try:
        ts = datetime.fromisoformat(published)
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ATHENS)
    return max(0.0, (now - ts).total_seconds() / 3600)


def confidence(deal: dict) -> float:
    """How much we trust the numbers of a deal, 0..1. Built only from facts
    we hold; nothing is inferred.

    reference price   0.35  the source states one (0.25 if it is a higher
                            price we recorded ourselves in the last weeks)
    tracked           0.15  we have seen the deal on 2+ days (0.05 on one)
    several sites     0.15  2+ independent sites list it
    shop named        0.10
    expiry known      0.10
    image verified    0.05
    category exact    0.10  a real subcategory, not "Γενικά"
    """
    c = 0.0
    if deal.get("old_price") is not None:
        c += 0.35 if deal.get("ref") == "source" else 0.25
    seen = deal.get("seen_days") or 0
    c += 0.15 if seen >= 2 else 0.05 if seen == 1 else 0
    c += 0.15 if deal.get("source_count", 1) >= 2 else 0
    c += 0.10 if deal.get("shop") else 0
    c += 0.10 if deal.get("expires") else 0
    c += 0.05 if deal.get("img") else 0
    c += 0.10 if deal.get("subcategory") not in (None, "", "Γενικά") else 0
    return round(min(c, 1.0), 2)


def score(deal: dict, now: datetime) -> float:
    """0..100. The shown discount alone no longer decides: a 90% claim with
    nothing behind it ranks below a well-documented 50%."""
    disc = min((deal.get("drop") or 0) / 80, 1)
    saving = deal.get("saving") or 0
    euros = min(math.log10(1 + saving) / math.log10(1 + 300), 1)  # 300€ saved = full marks
    cons = min(deal.get("source_count", 1) / 4, 1)
    pop = min((deal.get("votes") or 0) / 150, 1)
    hrs = hours_since(deal.get("published"), now)
    fresh = 0.0 if hrs is None else max(0.0, 1 - hrs / 48)
    left = days_left(deal, now.astimezone(ATHENS).date())
    urgent = 1 if left is not None and 0 <= left <= 2 else 0
    conf = confidence(deal)
    deal["confidence"] = conf
    s = (0.30 * disc + 0.15 * euros + 0.15 * conf + 0.15 * cons
         + 0.10 * pop + 0.10 * fresh + 0.05 * urgent)
    return round(s * 100, 1)


# -- Step 6: why -------------------------------------------------------------
def why(deal: dict, today: date) -> str:
    parts = [f"σε {deal.get('source_count', 1)} site"]
    if deal.get("drop"):
        parts.append(f"-{deal['drop']}%")  # integer from validation.clean()
    votes = deal.get("votes") or 0
    if votes:
        parts.append(f"{votes} ψήφοι" if votes != 1 else "1 ψήφος")
    left = days_left(deal, today)
    if left is not None and 0 <= left <= 2:
        parts.append({0: "λήγει σήμερα", 1: "λήγει αύριο"}.get(left, "λήγει σε 2 μέρες"))
    return " · ".join(parts)


# -- Step 5: selection ------------------------------------------------------
def reject_reason(deal: dict, today: date) -> str | None:
    if deal.get("price") is None:
        return "χωρίς τιμή"
    left = days_left(deal, today)
    if left is not None and left < 0:
        return "έληξε"
    min_drop = MIN_DROP_BY_CATEGORY.get(deal.get("category"), MIN_DROP)
    if (deal.get("drop") or 0) < min_drop and deal.get("source_count", 1) < MIN_SOURCES:
        return f"έκπτωση <{min_drop:.0f}% σε 1 μόνο site"
    if deal.get("category") not in CATEGORY_ORDER:
        return "εκτός κατηγοριών (Άλλα)"
    return None


def _shop_key(deal: dict) -> str | None:
    """Deals without a known shop (travel posts, private sellers) are not capped."""
    return normalize_shop(deal.get("shop")) or None


def _top(deals: list[dict]) -> list[dict]:
    out: list[dict] = []
    per_shop: Counter = Counter()
    for d in deals:  # already sorted by score
        key = _shop_key(d)
        if key is not None and per_shop[key] >= PER_SHOP:
            continue
        if key is not None:
            per_shop[key] += 1
        out.append(d)
        if len(out) == TOP_N:
            break
    return out


def select_lists(merged: list[dict], now: datetime) -> tuple[list[dict], list[dict], Counter, list[dict], dict]:
    """Top TOP_N per category and per subcategory.

    Returns (lists, shown deals, rejection counts, eligible deals, tree).
    tree = categories.build_tree(eligible): only categories/subcategories that
    have at least one deal on the page, in display order.
    lists = [{"name": cat, "top": [ids], "subcategories": [{"name": sub, "top": [ids]}]}]
    """
    today = now.astimezone(ATHENS).date()
    rejected: Counter = Counter()
    eligible = []
    for d in merged:
        reason = reject_reason(d, today)
        if reason:
            rejected[reason] += 1
            continue
        d["score"] = score(d, now)
        d["why"] = why(d, today)
        eligible.append(d)
    eligible.sort(key=lambda d: (d["score"], d.get("drop") or 0), reverse=True)
    tree = build_tree(eligible)

    lists = []
    shown: dict[str, dict] = {}
    for cat, subs in tree.items():
        in_cat = [d for d in eligible if d["category"] == cat]
        entry = {"name": cat, "top": [], "subcategories": []}
        for d in _top(in_cat):
            entry["top"].append(d["id"])
            shown[d["id"]] = d
        for sub in subs:
            top = _top([d for d in in_cat if d["subcategory"] == sub])
            entry["subcategories"].append({"name": sub, "top": [d["id"] for d in top]})
            shown.update((d["id"], d) for d in top)
        lists.append(entry)
    rejected[f"δεν μπήκε σε κανένα top {TOP_N}"] = len(eligible) - len(shown)
    return lists, list(shown.values()), rejected, eligible, tree


def date_from_relative(text: str, today: date) -> str | None:
    """'λήγει σε 4 μέρες' / 'Λήγει σε 1 ημέρα' / '5 ώρες' -> 'DD/MM/YYYY'."""
    t = base_normalize(text)
    m = re.search(r"(\d+)\s*(ημερ|μερ|ωρ|λεπτ)", t)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    days = n if unit in ("ημερ", "μερ") else 0
    return (today + timedelta(days=days)).strftime("%d/%m/%Y")
