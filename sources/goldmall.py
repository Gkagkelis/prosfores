"""goldmall.gr - local deals (massage/spa, hair removal, beauty, car care,
food, travel) in Athens, Piraeus, Thessaloniki and other cities.

Each zone page lists <div class="deal-box"> cards:
  a[href]                  goldmall's own deal page (what we link to)
  img.lazyload[data-src]   image, protocol-relative
  .deal-discount           "Έκπτωση -19%"
  .deal-author             "Massaggio Dall' oro | Σαλαμίνα"  (merchant | area)
  h2 a                     title
  .deal-old-price          "47,00€";  .deal-price = old + new price
robots.txt: "User-agent: *" with no rules.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

import http_client
from sources import make_deal, parse_percent, parse_price

log = logging.getLogger("goldmall")

NAME = "Goldmall"
BASE = "https://www.goldmall.gr/"
# Specific zones first: a deal listed in several zones keeps the first one.
# Measured 2026-12-10: zones that added nothing new (empty, or fully
# covered by an earlier zone) are left out; the server needs ~3.5s a page.
ZONES = [
    "apotrixosi-laser-athina-peiraias", "apotrixwsh-me-keri-p4eaj",
    "massage-spa", "massage-2-atomwn-ohtqj", "masaz-massage-spa",
    "prosfores-manicure-pedicure-athina-peiraias",
    "prosfores-soma-prosopo-athina-peiraias", "omorfia-eyeksia",
    "ygeia-enallaktikes-therapeies",
    "autokinito-mixani-athina-peiraias", "aytokinhto",
    "spiti-qv3re",
    "restaurants-estiatoria",
    "taksidia-ekdromes", "prosfores-stin-ellada",
]

_PRICE_RE = re.compile(r"(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?)\s*€")


def _cards(html: str, zone: str) -> list[dict]:
    tree = LexborHTMLParser(html)
    out = []
    for box in tree.css("div.deal-box"):
        link = box.css_first("h2 a") or box.css_first("a[href]")
        if not link or not link.attributes.get("href"):
            continue
        url = urljoin(BASE, link.attributes["href"])
        title = link.attributes.get("title") or link.text(strip=True)
        img = box.css_first("img.lazyload")
        src = (img.attributes.get("data-src") or img.attributes.get("src")) if img else None
        if src and src.startswith("//"):
            src = "https:" + src
        if src and "lazyplaceholder" in src:
            src = None
        price_node = box.css_first(".deal-price")
        prices = _PRICE_RE.findall(price_node.text(separator=" ")) if price_node else []
        old = box.css_first(".deal-old-price")
        author = box.css_first(".deal-author")
        shop = author.text(strip=True).split("|")[0].strip() if author else ""
        discount = box.css_first(".deal-discount")
        out.append(
            make_deal(
                source=NAME,
                title=title,
                url=url,
                img=urljoin(BASE, src) if src else None,
                shop=shop,
                # "prosfores-stin-ellada" mixes everything: let the title decide
                source_category=None if zone == "prosfores-stin-ellada" else zone,
                price=parse_price(prices[-1]) if prices else None,
                old_price=parse_price(old.text()) if old else None,
                drop=parse_percent(discount.text()) if discount else None,
            )
        )
    return out


def scrape() -> list[dict]:
    by_url: dict[str, dict] = {}
    failures = 0
    for zone in ZONES:
        try:
            cards = _cards(http_client.get_text(BASE + zone), zone)
        except http_client.FetchError as exc:
            failures += 1
            log.warning("zone %s skipped: %s", zone, exc)
            if failures >= 3 and not by_url:
                raise  # the whole site is failing, not one zone
            continue
        for d in cards:
            by_url.setdefault(d["url"], d)
    return list(by_url.values())
