"""kouponakis.gr - coupon codes (Next.js App Router, server-rendered HTML).

Access: the site sits behind Vercel's firewall. On 2026-12-10 the first
requests got HTTP 403 "Vercel Security Checkpoint" (a JavaScript challenge),
later ones got the real page. We never solve or bypass the challenge: when it
appears, the run logs it as a failure for that day.

Each coupon card on the home page is anchored by
  a[href="/katastima/<shop>#modal-coupon-<id>"]   ("Δες τον κωδικό")
and, inside the same card:
  h3                                   title
  div[style*="font-size:2rem"]         "50%" / "12€"
  span.text-xs  "Λήγει σήμερα" / "Λήγει σε 3 ημέρες"
  a[href="/katastima/<shop>"]          "<Shop> κωδικοί έκπτωσης"
/feed.xml lists shops, not coupons, so it is not used.
Coupons have no product price: always rejected by the "no price" rule.
"""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

import http_client
from rank import ATHENS, date_from_relative
from sources import make_deal, parse_percent

NAME = "Kouponakis"
BASE = "https://kouponakis.gr/"

_SUFFIX_RE = re.compile(r"\s*κωδικοί έκπτωσης\s*$", re.IGNORECASE)


def _card(anchor):
    n = anchor
    for _ in range(8):
        n = n.parent
        if n is None:
            return None
        if n.css_first("h3"):
            return n
    return None


def scrape() -> list[dict]:
    tree = LexborHTMLParser(http_client.get_text(BASE))
    today = datetime.now(ATHENS).date()
    deals: dict[str, dict] = {}
    for a in tree.css('a[href*="#modal-coupon-"]'):
        url = urljoin(BASE, a.attributes["href"])
        card = _card(a)
        if card is None or url in deals:
            continue
        title = card.css_first("h3").text(strip=True)
        value = card.css_first('div[style*="font-size:2rem"]')
        shop_link = None
        for link in card.css('a[href^="/katastima/"]'):
            if "#" not in link.attributes["href"]:
                shop_link = link
        shop = _SUFFIX_RE.sub("", shop_link.text(strip=True)) if shop_link else ""
        if not shop:  # top strip cards: /katastima/<shop>#modal-coupon-<id>
            shop = a.attributes["href"].split("#")[0].rstrip("/").split("/")[-1]
        expires = None
        for span in card.css("span.text-xs"):
            txt = span.text(strip=True)
            if txt.startswith("Λήγει σήμερα"):
                expires = today.strftime("%d/%m/%Y")
            elif txt.startswith("Λήγει"):
                expires = date_from_relative(txt, today) or expires
        img = card.css_first("img")
        deals[url] = make_deal(
            source=NAME,
            title=title,
            url=url,
            img=urljoin(BASE, img.attributes["src"]) if img and img.attributes.get("src") else None,
            shop=shop,
            price=None,
            drop=parse_percent(value.text(strip=True) if value else title),
            expires=expires,
        )
    if not deals and "Vercel Security Checkpoint" in tree.html[:20000]:
        raise http_client.Blocked("Vercel Security Checkpoint")
    return list(deals.values())
