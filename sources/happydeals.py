"""happydeals.gr - deals site: holidays in Greece/abroad, cruises, massage,
hair removal, beauty, car care, food, tech.

Zone pages /zone.php?cat=<zone> list <div class="post type-deal"> cards:
  h2.entry-title a       title + happydeals' own deal page (deals.php?id=N)
  .post-image img        image
  .deals-loop-price      "από 70€"
  .deal-savings          "-44%"
  .deal-worth            "125€" (original value)
  .recent_deadline       seconds until the deal ends
No robots.txt (404) - no restrictions declared.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from urllib.parse import quote, urljoin

from selectolax.lexbor import LexborHTMLParser

import http_client
from rank import ATHENS
from sources import make_deal, parse_percent, parse_price

log = logging.getLogger("happydeals")

NAME = "Happydeals"
BASE = "https://www.happydeals.gr/"
# Krouazieres, zaxaroplasteia, "Προϊόντα Supermarket": everything they list
# is already in apodraseis/faghto/home (measured 2026-12-10).
ZONES = [
    "apodraseis ellada", "abroad",
    "massage", "apotrixosh", "face", "Hair", "nails", "adynatisma", "health",
    "car", "autokinito",
    "faghto",
    "Τεχνολογία", "home",
]


def _cards(html: str, zone: str, now: datetime) -> list[dict]:
    tree = LexborHTMLParser(html)
    out = []
    for post in tree.css("div.post.type-deal"):
        link = post.css_first("h2.entry-title a")
        if not link or not link.attributes.get("href"):
            continue
        img = post.css_first(".post-image img")
        price = post.css_first(".deals-loop-price")
        worth = post.css_first(".deal-worth")
        savings = post.css_first(".deal-savings")
        deadline = post.css_first(".recent_deadline")
        expires = None
        if deadline and deadline.text(strip=True).isdigit():
            expires = (now + timedelta(seconds=int(deadline.text(strip=True)))).strftime("%d/%m/%Y")
        out.append(
            make_deal(
                source=NAME,
                title=link.text(strip=True) or link.attributes.get("title", ""),
                url=urljoin(BASE, link.attributes["href"]),
                img=urljoin(BASE, img.attributes["src"]) if img and img.attributes.get("src") else None,
                shop="",  # the merchant is not on the card
                source_category=zone,
                price=parse_price(price.text().replace("από", "")) if price else None,
                old_price=parse_price(worth.text()) if worth else None,
                drop=parse_percent(savings.text()) if savings else None,
                expires=expires,
            )
        )
    return out


def scrape() -> list[dict]:
    now = datetime.now(ATHENS)
    by_url: dict[str, dict] = {}
    failures = 0
    for zone in ZONES:
        url = f"{BASE}zone.php?cat={quote(zone)}"
        try:
            cards = _cards(http_client.get_text(url), zone, now)
        except http_client.FetchError as exc:
            failures += 1
            log.warning("zone %s skipped: %s", zone, exc)
            if failures >= 3 and not by_url:
                raise
            continue
        for d in cards:
            by_url.setdefault(d["url"], d)
    return list(by_url.values())
