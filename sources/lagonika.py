"""lagonika.gr - Next.js; read __NEXT_DATA__, never CSS.

STATUS (2026-12-10): NOT VERIFIED. Cloudflare answers HTTP 403
("Attention Required!") to an honest bot User-Agent on every path,
robots.txt included, so the http client treats the host as disallowed and
this adapter fails fast with that reason. We do not spoof a browser.

Because the payload could not be inspected, the parser does not rely on
fixed field names: it walks the whole __NEXT_DATA__ tree and keeps every
object that has a title and a price, reading each field from a list of
likely key names. See README "lagonika: τι να ελέγξεις στο DevTools".
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from urllib.parse import urljoin

import http_client
from rank import ATHENS
from sources import make_deal, parse_percent, parse_price

NAME = "Lagonika"
BASE = "https://www.lagonika.gr/"
PAGES = [
    "",
    "category/computers/",
    "category/kinita/",
    "category/eidi-super-market/",
    "category/ygeia-omorfia/",
    "category/taksidia/",
    "category/moda/",
    "category/fagito/",
]

_NEXT_RE = re.compile(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

TITLE_KEYS = ("title", "name", "headline")
PRICE_KEYS = ("price", "newPrice", "new_price", "salePrice", "finalPrice", "currentPrice", "priceNew")
OLD_KEYS = ("oldPrice", "old_price", "originalPrice", "regularPrice", "initialPrice", "priceOld", "listPrice")
DROP_KEYS = ("discount", "discountPercent", "discount_percentage", "percentage", "percent")
VOTE_KEYS = ("votes", "voteCount", "votesCount", "score", "points", "likes", "rating", "temperature")
URL_KEYS = ("url", "link", "permalink", "href", "uri", "slug")
IMG_KEYS = ("image", "img", "thumbnail", "featuredImage", "featured_image", "imageUrl", "photo", "picture")
SHOP_KEYS = ("shop", "store", "merchant", "katastima", "retailer", "brand")
CAT_KEYS = ("category", "categories", "primaryCategory")
EXP_KEYS = ("expires", "expiry", "expiresAt", "expiryDate", "expirationDate", "endDate", "lixi", "validUntil")
PUB_KEYS = ("date", "publishedAt", "published", "createdAt", "created_at", "datePublished", "dateGmt")


def _first(obj: dict, keys: tuple[str, ...]):
    for k in keys:
        v = obj.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def _text(v) -> str | None:
    """Unwrap {"rendered": ...}, {"name": ...}, {"url": ...}, lists."""
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        v = _first(v, ("rendered", "name", "title", "slug", "url", "src", "sourceUrl", "source_url"))
        return _text(v)
    if v is None:
        return None
    return re.sub(r"<[^>]+>", "", str(v)).strip() or None


def _date_ddmmyyyy(v) -> str | None:
    s = _text(v)
    if not s:
        return None
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}"
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(ATHENS).strftime("%d/%m/%Y")
    except ValueError:
        return None


def _iso(v) -> str | None:
    s = _text(v)
    if not s:
        return None
    try:
        ts = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ATHENS)
    return ts.replace(microsecond=0).isoformat()


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def parse_next_data(html: str, page_url: str) -> list[dict]:
    m = _NEXT_RE.search(html)
    if not m:
        raise http_client.FetchError(f"no __NEXT_DATA__ on {page_url} (App Router? check DevTools)")
    data = json.loads(m.group(1))
    deals = []
    for obj in _walk(data):
        title = _text(_first(obj, TITLE_KEYS))
        price = parse_price(_text(_first(obj, PRICE_KEYS)))
        if not title or price is None:
            continue
        url = _text(_first(obj, URL_KEYS))
        if not url:
            continue
        url = urljoin(BASE, url)
        if "lagonika.gr" not in url:
            continue  # never link to the shop; only to lagonika's own page
        votes = _first(obj, VOTE_KEYS)
        deals.append(
            make_deal(
                source=NAME,
                title=title,
                url=url,
                img=_text(_first(obj, IMG_KEYS)),
                shop=_text(_first(obj, SHOP_KEYS)),
                source_category=_text(_first(obj, CAT_KEYS)),
                price=price,
                old_price=parse_price(_text(_first(obj, OLD_KEYS))),
                drop=parse_percent(f"{_text(_first(obj, DROP_KEYS)) or ''}%"),
                votes=int(parse_price(_text(votes)) or 0) if votes is not None else 0,
                published=_iso(_first(obj, PUB_KEYS)),
                expires=_date_ddmmyyyy(_first(obj, EXP_KEYS)),
            )
        )
    return deals


def scrape() -> list[dict]:
    seen: dict[str, dict] = {}
    for path in PAGES:
        url = urljoin(BASE, path)
        for d in parse_next_data(http_client.get_text(url), url):
            seen.setdefault(d["url"], d)
    return list(seen.values())
