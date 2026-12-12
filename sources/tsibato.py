"""tsibato.gr - aggregator of Greek deal sites (hotels, spa, restaurants...).

Two public views of the same deals, joined on the deal id (/dd/<id>/...):
  /rss             title, category, pubDate, price  (no old price)
  HTML listings    <article class="card">:
                     .card__title a[href=/dd/<id>/...]   title + tsibato's page
                     .card__meta span:first-child        deal site ("Ekdromi.gr")
                     .price strong / .price s            price / original price
                     .sticker                            "-30%"
                     dl.facts "Λήγει σε" -> "1 ημέρα"    expiry
We link to tsibato's /dd/ page; robots.txt disallows /d/ (their redirect).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser

import http_client
from rank import ATHENS, date_from_relative
from sources import make_deal, parse_percent, parse_price

log = logging.getLogger("tsibato")

NAME = "Tsibato"
BASE = "https://www.tsibato.gr/"
NEW_PAGES = 3  # /deals/new?page=1..3
FALLBACK_CATEGORIES = [
    "hotels", "travel", "restaurants", "entertainment", "beauty", "health", "services",
    "products", "bodycare", "face", "nails", "hair", "spa", "jewelry", "fashion",
    "home", "cosmetics", "tech", "other-products",
]

_ID_RE = re.compile(r"/dd/(\d+)")
_RSS_PRICE_RE = re.compile(r"\s+[–-]\s+([\d.,]+)\s*€\s*$")


def _deal_id(url: str) -> str | None:
    m = _ID_RE.search(url)
    return m.group(1) if m else None


def _rss(xml: str) -> dict[str, dict]:
    tree = LexborHTMLParser(xml)
    out = {}
    for item in tree.css("item"):
        # lexbor parses <link> as a void HTML element; the URL sits in <guid>
        guid = item.css_first("guid")
        url = guid.text(strip=True) if guid else ""
        did = _deal_id(url)
        if not did:
            continue
        title = item.css_first("title").text(strip=True) if item.css_first("title") else ""
        price = None
        m = _RSS_PRICE_RE.search(title)
        if m:
            price = parse_price(m.group(1))
            title = title[: m.start()]
        pub = item.css_first("pubdate")
        published = None
        if pub:
            try:
                published = parsedate_to_datetime(pub.text(strip=True)).astimezone(ATHENS).isoformat()
            except (TypeError, ValueError):
                pass
        desc = item.css_first("description")
        shop = None
        if desc:
            dm = re.search(r"από\s+(.+)$", desc.text(strip=True))
            shop = dm.group(1).strip() if dm else None
        cat = item.css_first("category")
        out[did] = {
            "url": url,
            "title": title.strip(),
            "price": price,
            "published": published,
            "category": cat.text(strip=True) if cat else None,
            "shop": shop,
        }
    return out


def _cards(html: str, category: str | None, rss: dict[str, dict]) -> tuple[list[dict], list[str]]:
    tree = LexborHTMLParser(html)
    today = datetime.now(ATHENS).date()
    deals = []
    for card in tree.css("article.card"):
        a = card.css_first(".card__title a")
        if not a or not a.attributes.get("href"):
            continue
        url = urljoin(BASE, a.attributes["href"])
        did = _deal_id(url)
        info = rss.get(did or "", {})
        shop_node = card.css_first(".card__meta span")
        img = card.css_first(".card__media img")
        old = card.css_first(".price s")
        expires = None
        for fact in card.css("dl.facts div"):
            dt, dd = fact.css_first("dt"), fact.css_first("dd")
            if dt and dd and "Λήγει" in dt.text():
                expires = date_from_relative(dd.text(strip=True), today)
        deals.append(
            make_deal(
                source=NAME,
                title=a.text(strip=True),
                url=url,
                img=urljoin(BASE, img.attributes["src"]) if img and img.attributes.get("src") else None,
                shop=shop_node.text(strip=True) if shop_node else info.get("shop"),
                source_category=category or info.get("category"),
                price=parse_price(card.css_first(".price strong").text()) if card.css_first(".price strong") else None,
                old_price=parse_price(old.text().replace("αρχική τιμή", "")) if old else None,
                drop=parse_percent(card.css_first(".sticker").text() if card.css_first(".sticker") else None),
                published=info.get("published"),
                expires=expires,
            )
        )
    cats = []
    for link in tree.css('a[href^="/category/"]'):
        slug = link.attributes["href"].rstrip("/").split("/")[-1]
        if slug and slug not in cats:
            cats.append(slug)
    return deals, cats


def scrape() -> list[dict]:
    rss = _rss(http_client.get_text(BASE + "rss"))
    by_url: dict[str, dict] = {}
    categories: list[str] = []

    for page in range(1, NEW_PAGES + 1):
        url = f"{BASE}deals/new" + (f"?page={page}" if page > 1 else "")
        try:
            html = http_client.get_text(url)
        except http_client.FetchError:
            if page == 1:
                raise
            break  # no further page
        cards, cats = _cards(html, None, rss)
        categories = categories or cats
        if not cards:
            break
        for d in cards:
            by_url.setdefault(d["url"], d)

    for slug in categories or FALLBACK_CATEGORIES:
        try:
            cards, _ = _cards(http_client.get_text(f"{BASE}category/{slug}"), slug, rss)
        except http_client.FetchError as exc:
            log.warning("category %s skipped: %s", slug, exc)
            continue
        for d in cards:
            by_url[d["url"]] = d  # category page knows the category

    # RSS items never seen in a listing: price only, no original price
    seen_ids = {_deal_id(u) for u in by_url}
    for did, info in rss.items():
        if did in seen_ids or not info["title"]:
            continue
        by_url[info["url"]] = make_deal(
            source=NAME,
            title=info["title"],
            url=info["url"],
            shop=info["shop"],
            source_category=info["category"],
            price=info["price"],
            published=info["published"],
        )
    return list(by_url.values())
