"""travelmania365.eu - Blogger JSON feed (no HTML scraping).

The summary feed is the same Blogger API as /feeds/posts/default but without
the full post body, which we never use (no copying of descriptions).

Blogger trap: with max-results=500 it returns a size-truncated page (~29
entries) while its own `next` link jumps to start-index=501, silently
skipping everything in between. We advance start-index by the number of
entries actually received instead.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import http_client
from rank import ATHENS
from sources import make_deal

NAME = "Travelmania"
FEED = "https://www.travelmania365.eu/feeds/posts/summary?alt=json&max-results=500&start-index={start}"
MAX_AGE_DAYS = 7  # reposts of one route merge (price=min); keep stale prices out
MAX_PAGES = 10

# "38 ευρώ μετ' επιστροφής: ...", "Από 120€ ...", "...μόνο με 45,50 ευρώ"
_PRICE_RE = re.compile(r"(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:€|ευρώ|ευρω|euro)", re.IGNORECASE)


def _thumbnail(entry: dict) -> str | None:
    url = (entry.get("media$thumbnail") or {}).get("url")
    if not url:
        return None
    # Blogger sizes: /s72-c/ or /s72-w320-h214-c/ -> ask for a 400px-wide crop
    url = re.sub(r"/s72-c/", "/w400-h260-c/", url)
    return re.sub(r"/s72-(w\d+-h\d+-c)/", r"/\1/", url)


def _link(entry: dict) -> str | None:
    for link in entry.get("link", []):
        if link.get("rel") == "alternate":
            return link.get("href")
    return None


def scrape() -> list[dict]:
    cutoff = datetime.now(ATHENS) - timedelta(days=MAX_AGE_DAYS)
    deals: list[dict] = []
    start = 1
    for _ in range(MAX_PAGES):
        feed = http_client.get_json(FEED.format(start=start))["feed"]
        entries = feed.get("entry", [])
        if not entries:
            break
        too_old = False
        for e in entries:
            published = datetime.fromisoformat(e["published"]["$t"])
            if published < cutoff:
                too_old = True
                continue
            title = e["title"]["$t"].strip()
            url = _link(e)
            m = _PRICE_RE.search(title)
            if not url or not m:
                continue  # posts without a price in the title are articles, not deals
            deals.append(
                make_deal(
                    source=NAME,
                    title=title,
                    url=url,
                    img=_thumbnail(e),
                    shop="",
                    source_category="Ταξίδια",  # travel-only blog; labels are places
                    price=float(m.group(1).replace(",", ".")),
                    published=published.replace(microsecond=0).isoformat(),
                )
            )
        if too_old:
            break
        start += len(entries)
    return deals
