"""alepouditsa.gr - server-rendered HTML.

Products: <li class="tk tk--product"> with
  a.tk-stub[aria-label]   full title (the visible text is truncated with …)
  a.tk-detail[href]       alepouditsa's own deal page (what we link to)
  img.tk-photo            shop image (hotlinked)
  .tk-shop span           shop name
  .tk-price / .tk-was     "€10,99" / "€109,99"
  .tk-value               "-90%"
Coupons/offers: <li class="coupon-item"> - a discount but no price; they are
kept so they can merge with the same coupon elsewhere, and are then dropped
by the "no price" rule.

/proionta-se-prosfora lists ~120 products without category; each
/katigories/<slug>/ lists a few products plus coupons with category.
robots.txt disallows /prosfora/ (their redirect) - we never request it.
"""

from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

import http_client
from rank import ATHENS, date_from_relative
from sources import make_deal, parse_percent, parse_price

log = logging.getLogger("alepouditsa")

NAME = "Αλεπουδίτσα"
BASE = "https://www.alepouditsa.gr/"
ALL_PRODUCTS = "proionta-se-prosfora"
FALLBACK_CATEGORIES = [
    "moda", "texnologia", "omorfia", "taxidia", "spiti", "fagito", "farmakeio",
    "supermarket", "ygeia-diatrofi", "aftokinito-mixani", "ypiresies", "athlitika",
    "kosmimata-rologia", "paidi-paixnidi", "polykatastima", "optika",
]


def _text(node) -> str:
    return node.text(strip=True) if node else ""


def _parse_items(html: str, category: str | None) -> tuple[list[dict], list[str]]:
    tree = LexborHTMLParser(html)
    today = datetime.now(ATHENS).date()
    deals = []
    for li in tree.css("li.tk--product, li.coupon-item"):
        detail = li.css_first("a.tk-detail")
        if not detail or not detail.attributes.get("href"):
            continue
        url = urljoin(BASE, detail.attributes["href"])
        stub = li.css_first("a.tk-stub")
        title = (stub.attributes.get("aria-label") if stub else None) or _text(detail)
        img = li.css_first("img.tk-photo")
        is_product = "tk--product" in (li.attributes.get("class") or "")
        if is_product and category:
            # category pages append the site-wide product feed after their own
            # coupons: those products are not of this category
            continue
        ends = li.css_first(".tk-ends")
        deals.append(
            make_deal(
                source=NAME,
                title=title,
                url=url,
                img=urljoin(BASE, img.attributes["src"]) if img and img.attributes.get("src") else None,
                shop=_text(li.css_first(".tk-shop span")),
                source_category=category,
                price=parse_price(_text(li.css_first(".tk-price"))) if is_product else None,
                old_price=parse_price(_text(li.css_first(".tk-was"))) if is_product else None,
                drop=parse_percent(_text(li.css_first(".tk-value"))),
                expires=date_from_relative(_text(ends), today) if ends else None,
            )
        )
    slugs = []
    for a in tree.css('a.footer-link[href^="/katigories/"]'):
        slug = a.attributes["href"].strip("/").split("/")[-1]
        if slug and slug not in slugs:
            slugs.append(slug)
    return deals, slugs


def scrape() -> list[dict]:
    by_url: dict[str, dict] = {}
    products, slugs = _parse_items(http_client.get_text(BASE + ALL_PRODUCTS), None)
    for d in products:
        by_url[d["url"]] = d
    for slug in slugs or FALLBACK_CATEGORIES:
        try:
            items, _ = _parse_items(http_client.get_text(f"{BASE}katigories/{slug}/"), slug)
        except http_client.FetchError as exc:
            # one missing category page is not a source failure
            log.warning("category %s skipped: %s", slug, exc)
            continue
        for d in items:
            # the category page knows the category; prefer its record
            by_url[d["url"]] = d
    return list(by_url.values())
