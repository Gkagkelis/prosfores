"""livedeal.gr - coupon codes (WordPress + Voxel/Elementor).

What is reachable without JavaScript: the coupon cards rendered server-side
on the home page and on /kouponia/ (the "featured" set). Each card is a
.ts-preview containing a link to /kouponia/<slug>/ (livedeal's own page,
which we link to) and a /brand/<shop>/ link with the shop logo.
The rest of the archive is loaded by JavaScript; the WordPress REST API
answers 401 and the coupon RSS feed is empty, so we do not go further.

Coupons carry a discount but no product price: they are always rejected by
the "no price" rule, but can raise source_count when the same coupon is on
another site.
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urljoin

from selectolax.lexbor import LexborHTMLParser

import http_client
from sources import make_deal, parse_percent

NAME = "LiveDeal"
BASE = "https://livedeal.gr/"
PAGES = ["", "kouponia/"]

_COUPON_RE = re.compile(r"^https://livedeal\.gr/kouponia/[^/]+/?$")
_UNTIL_RE = re.compile(r"έως\s+(\d{1,2})/(\d{1,2})/(\d{4})")


def _brand(node):
    """Nearest ancestor that also holds a /brand/ link: (shop, logo)."""
    n = node
    for _ in range(12):
        n = n.parent
        if n is None:
            return None, None
        b = n.css_first('a[href*="/brand/"]')
        if b:
            slug = b.attributes["href"].rstrip("/").split("/")[-1]
            img = b.css_first("img")
            logo = (img.attributes.get("data-lazy-src") or img.attributes.get("src")) if img else None
            if logo and logo.startswith("data:"):
                logo = None
            alt = img.attributes.get("alt") if img else None
            return (alt or unquote(slug).replace("-", " ")), logo
    return None, None


def scrape() -> list[dict]:
    deals: dict[str, dict] = {}
    for path in PAGES:
        tree = LexborHTMLParser(http_client.get_text(urljoin(BASE, path)))
        for a in tree.css('a[href*="/kouponia/"]'):
            href = a.attributes["href"]
            title = a.text(strip=True)
            if not _COUPON_RE.match(href) or href in deals or len(title) < 12:
                continue
            shop, logo = _brand(a)
            m = _UNTIL_RE.search(title)
            expires = f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}" if m else None
            title = re.split(r"\s*Ισχύει\s", title)[0]
            deals[href] = make_deal(
                source=NAME,
                title=title,
                url=href,
                img=logo,
                shop=shop,
                price=None,
                drop=parse_percent(title),
                expires=expires,
                published=None,
            )
    return list(deals.values())
