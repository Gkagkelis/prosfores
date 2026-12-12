"""Source adapters. Each module exposes scrape() -> list[dict] in the deal schema.

ORDER is the run order (and the tie-break priority in merge).
"""

from __future__ import annotations

import re
from datetime import datetime

from categories import classify
from rank import ATHENS, fingerprint

ORDER = [
    "travelmania", "lagonika", "alepouditsa", "tsibato", "goldmall", "happydeals",
    "newsauto", "efylladia", "livedeal", "kouponakis",
]

_NUM_RE = re.compile(r"\d[\d.,]*")
_PCT_RE = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*%")


def parse_price(text: str | None) -> float | None:
    """'€1.299,90' -> 1299.9, '851,43 €' -> 851.43, '€4,9' -> 4.9, '596' -> 596.0"""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = _NUM_RE.search(text.replace("\xa0", " "))
    if not m:
        return None
    num = m.group(0).rstrip(".,")
    if "," in num:
        num = num.replace(".", "").replace(",", ".")
    elif re.search(r"\.\d{3}$", num):
        num = num.replace(".", "")
    try:
        return float(num)
    except ValueError:
        return None


def parse_percent(text: str | None) -> float | None:
    if not text:
        return None
    m = _PCT_RE.search(text)
    return float(m.group(1).replace(",", ".")) if m else None


def now_iso() -> str:
    return datetime.now(ATHENS).replace(microsecond=0).isoformat()


def make_deal(
    *,
    source: str,
    title: str,
    url: str,
    img: str | None = None,
    shop: str | None = None,
    source_category: str | None = None,
    price: float | None = None,
    old_price: float | None = None,
    drop: float | None = None,
    votes: int | None = None,
    published: str | None = None,
    expires: str | None = None,
) -> dict:
    title = re.sub(r"\s+", " ", title or "").strip()
    shop = (shop or "").strip()
    # price/old_price are kept exactly as the source shows them; run.py passes
    # every deal through validation.sane() and validation.clean(), which is the
    # only place `drop` is computed. The site's own percent (drop=) is not used.
    category, subcategory = classify(title, source_category)
    return {
        "id": fingerprint(title, shop),
        "title": title,
        "url": url,
        "img": img or None,
        "shop": shop,
        "category": category,
        "subcategory": subcategory,
        "price": price,
        "old_price": old_price,
        "drop": None,
        "votes": int(votes or 0),
        "published": published,
        "expires": expires,
        "sources": [source],
        "source_count": 1,
        "score": 0.0,
        "why": "",
    }
