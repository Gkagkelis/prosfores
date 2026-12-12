"""newsauto.gr / newsmoto.gr - dealer offers on new (and approved used) cars
and motorcycles: "Όφελος 3.000 ευρώ στην Pan America 1250 Special".

1. WordPress search feeds (public RSS) for "όφελος" and "μειωμένη τιμή",
   last MAX_AGE_DAYS days only.
2. One request per article to read two numbers from its paragraphs:
   the price ("ειδική τιμή των 24.000 ευρώ") and the benefit
   ("όφελος 3.000 ευρώ"). old_price = price + benefit.
   Nothing of the article text is stored, only the numbers.
Articles where no price is found keep price=None and are dropped by the
"no price" rule (typical for "benefit up to X on the whole range").
Links go to the article on newsauto/newsmoto, never to the dealer.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit

from selectolax.lexbor import LexborHTMLParser

import http_client
from rank import ATHENS
from sources import make_deal, parse_price

log = logging.getLogger("newsauto")

NAME = "NewsAuto"
FEED = "https://www.newsauto.gr/?s={q}&feed=rss2"
QUERIES = ["όφελος", "μειωμένη τιμή"]
MAX_AGE_DAYS = 21
MAX_ARTICLES = 12
MIN_PRICE_CAR = 6000
MIN_PRICE_MOTO = 1500

_NUM = r"(\d{1,3}(?:\.\d{3})+|\d{3,6})"
_EUR = r"\s*(?:ευρώ|€)"
_BENEFIT_RE = re.compile(
    r"(?:όφελος|έκπτωση)(?:\s+(?:που\s+φτάνει\s+)?(?:έως|μέχρι)(?:\s+και)?)?(?:\s+(?:των|τις|τα|στα))?\s+" + _NUM + _EUR,
    re.IGNORECASE,
)
_PRICE_RE = re.compile(
    r"(?:τιμή|τιμής|τιμές|κοστίζει|διατίθεται|προσφέρεται|μόνο)\D{0,40}?" + _NUM + _EUR,
    re.IGNORECASE,
)


def _article_numbers(html: str) -> tuple[float | None, float | None, str | None]:
    tree = LexborHTMLParser(html)
    paragraphs = []
    for p in tree.css("p"):
        n, skip = p, False
        for _ in range(12):
            n = n.parent
            if n is None:
                break
            if n.tag in ("header", "footer", "aside", "nav"):
                skip = True
                break
        if not skip:
            text = p.text(separator=" ", strip=True)
            if len(text) > 40:
                paragraphs.append(text)
    body = re.sub(r"\s+", " ", " ".join(paragraphs))
    pm = _PRICE_RE.search(body)
    bm = _BENEFIT_RE.search(body)
    og = tree.css_first('meta[property="og:image"]')
    return (
        parse_price(pm.group(1)) if pm else None,
        parse_price(bm.group(1)) if bm else None,
        og.attributes.get("content") if og else None,
    )


def _feed(xml: str) -> list[tuple[str, str, datetime]]:
    tree = LexborHTMLParser(xml)
    out = []
    for item in tree.css("item"):
        title = item.css_first("title")
        guid = item.css_first("guid")
        comments = item.css_first("comments")
        pub = item.css_first("pubdate")
        # lexbor treats <link> as void; the permalink is also in <comments>/<guid>
        url = None
        if comments and comments.text(strip=True).startswith("http"):
            url = comments.text(strip=True).split("#")[0]
        if not url and guid and guid.text(strip=True).startswith("http"):
            url = guid.text(strip=True)
        m = re.search(r"<link>\s*(https?://[^<\s]+)", item.html or "")
        if m:
            url = m.group(1)
        if not (title and url and pub):
            continue
        try:
            when = parsedate_to_datetime(pub.text(strip=True)).astimezone(ATHENS)
        except (TypeError, ValueError):
            continue
        out.append((title.text(strip=True), url, when))
    return out


def scrape() -> list[dict]:
    cutoff = datetime.now(ATHENS) - timedelta(days=MAX_AGE_DAYS)
    articles: dict[str, tuple[str, datetime]] = {}
    for q in QUERIES:
        for title, url, when in _feed(http_client.get_text(FEED.format(q=quote(q)))):
            if when >= cutoff and re.search(r"όφελος|μειωμένη τιμή|προσφορ|έκπτωση", title, re.I):
                articles.setdefault(url, (title, when))

    deals = []
    newest = sorted(articles.items(), key=lambda kv: kv[1][1], reverse=True)[:MAX_ARTICLES]
    for url, (title, when) in newest:
        try:
            price, benefit, img = _article_numbers(http_client.get_text(url))
        except http_client.FetchError as exc:
            log.warning("article skipped: %s", exc)
            continue
        host = urlsplit(url).netloc
        moto = "newsmoto" in host
        if price and price < (MIN_PRICE_MOTO if moto else MIN_PRICE_CAR):
            price = None  # the number was a benefit or a monthly rate, not a price
        old = price + benefit if price and benefit and benefit < price else None
        deals.append(
            make_deal(
                source=NAME,
                title=title,
                url=url,
                img=img,
                shop="",
                source_category="vehicle-moto" if moto else "vehicle-car",
                price=price,
                old_price=old,
                published=when.replace(microsecond=0).isoformat(),
            )
        )
    return deals
