"""efylladia.gr - supermarket / retail leaflets.

/fylladia lists every active leaflet as an <a href="/<section>/<shop>/fylladia/<id>">
whose text is: shop | title | "Από:" | "10 Δεκεμβρίου 2026" | "Έως:" | "17 Δεκεμβρίου 2026" | status

A leaflet is a set of scanned pages: there is no per-product price in the
HTML. Leaflets are therefore collected with price=None and are always
rejected by the "no price" rule; they still count in the statistics.
"""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

import http_client
from rank import ATHENS, base_normalize
from sources import make_deal

NAME = "eFylladia"
BASE = "https://efylladia.gr/"

_HREF_RE = re.compile(r"^/([^/]+)/[^/]+/fylladia/\d+$")
_MONTHS = {
    "ιανουαριου": 1, "φεβρουαριου": 2, "μαρτιου": 3, "απριλιου": 4, "μαιου": 5, "ιουνιου": 6,
    "ιουλιου": 7, "αυγουστου": 8, "σεπτεμβριου": 9, "οκτωβριου": 10, "νοεμβριου": 11, "δεκεμβριου": 12,
}
_DATE_RE = re.compile(r"(\d{1,2})\s+([α-ω]+)\s+(\d{4})")


def _greek_date(text: str) -> datetime | None:
    m = _DATE_RE.search(base_normalize(text))
    if not m:
        return None
    month = _MONTHS.get(m.group(2))
    if not month:
        return None
    return datetime(int(m.group(3)), month, int(m.group(1)), tzinfo=ATHENS)


def scrape() -> list[dict]:
    tree = LexborHTMLParser(http_client.get_text(BASE + "fylladia"))
    seen = set()
    deals = []
    for a in tree.css("a[href]"):
        href = a.attributes["href"]
        m = _HREF_RE.match(href)
        if not m or href in seen:
            continue
        seen.add(href)
        parts = [p.strip() for p in a.text(separator="|", strip=True).split("|") if p.strip()]
        if len(parts) < 2:
            continue
        shop, title = parts[0], parts[1]
        start = end = None
        for i, p in enumerate(parts):
            if p.startswith("Από") and i + 1 < len(parts):
                start = _greek_date(parts[i + 1])
            if p.startswith("Έως") and i + 1 < len(parts):
                end = _greek_date(parts[i + 1])
        img = a.css_first("img")
        img_url = None
        if img:
            img_url = img.attributes.get("src")
            if not img_url:
                srcset = img.attributes.get("srcset") or ""
                img_url = srcset.split(" ")[0] or None
        deals.append(
            make_deal(
                source=NAME,
                title=title,
                url=urljoin(BASE, href),
                img=img_url,
                shop=shop,
                source_category=m.group(1),  # super-market / spiti-kipos / moda-athlitika-rouxa / diafora
                price=None,
                published=start.isoformat() if start else None,
                expires=end.strftime("%d/%m/%Y") if end else None,
            )
        )
    return deals
