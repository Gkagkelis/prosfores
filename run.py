#!/usr/bin/env python3
"""Daily run: scrape every source -> merge -> score -> keep the best 7 per (sub)category.

  python run.py                 full run, writes data/deals.json, history.json, images.json
  python run.py --dry-run       writes nothing, prints statistics
  python run.py --debug         also saves every downloaded page to /tmp/prosfores-debug/
  python run.py --only travelmania,tsibato
  python run.py --dry-run --audit   also prints samples to check prices by eye
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import random
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import categories
import http_client
import rank
import validation
from sources import ORDER

ROOT = Path(__file__).resolve().parent
DEALS_PATH = ROOT / "data" / "deals.json"
HISTORY_PATH = ROOT / "data" / "history.json"
IMAGES_PATH = ROOT / "data" / "images.json"
TREE_PATH = ROOT / "data" / "tree.json"
STATUS_PATH = ROOT / "data" / "status.json"
PREMIUM_PATH = ROOT / "data" / "private" / "premium.json"   # gitignored: never published

# Fields used for ranking only, never published.
INTERNAL_FIELDS = ("seen_days",)
SCRAPE_DEADLINE = 210   # no new source starts after this
DEADLINE_SECONDS = 280  # image checks stop here; whole run stays under 5 minutes
HISTORY_KEEP_DAYS = 60
HISTORY_MAX_POINTS = 60
HISTORY_DROP_DAYS = 30  # a lower price than any seen in the last 30 days counts as a drop
IMAGE_RECHECK_DAYS = 7

log = logging.getLogger("run")


def run_sources(names: list[str], started: float) -> tuple[list[dict], list[dict]]:
    deals: list[dict] = []
    status: list[dict] = []
    for name in names:
        if time.monotonic() - started > SCRAPE_DEADLINE:
            log.error("SKIP  %-12s time budget of %ss exhausted", name, SCRAPE_DEADLINE)
            status.append({"source": name, "ok": False, "count": 0, "error": "time budget exhausted"})
            continue
        t0 = time.monotonic()
        before = http_client.client().requests
        try:
            module = importlib.import_module(f"sources.{name}")
            found = module.scrape()
        except Exception as exc:  # one broken source must never stop the others
            reason = f"{type(exc).__name__}: {exc}"
            log.error("FAIL  %-12s %s", name, reason)
            status.append({"source": name, "ok": False, "count": 0, "error": reason})
            continue
        took = time.monotonic() - t0
        reqs = http_client.client().requests - before
        if not found:
            log.warning("EMPTY %-12s 0 deals (%d requests, %.1fs)", name, reqs, took)
            status.append({"source": name, "ok": False, "count": 0, "error": "0 deals parsed"})
            continue
        log.info("OK    %-12s %4d deals (%d requests, %.1fs)", name, len(found), reqs, took)
        status.append({"source": name, "ok": True, "count": len(found), "error": None})
        deals.extend(found)
    return deals, status


def validate(raw: list[dict]) -> tuple[list[dict], Counter, dict[str, list[dict]]]:
    """validation.sane() on every deal, before merge. Returns the kept deals
    (cleaned), the rejection counts and a few rejected examples per reason."""
    kept: list[dict] = []
    reasons: Counter = Counter()
    examples: dict[str, list[dict]] = {}
    for d in raw:
        ok, reason = validation.sane(d)
        if ok:
            kept.append(validation.clean(d))
        else:
            reasons[reason] += 1
            examples.setdefault(reason, []).append(d)
    return kept, reasons, examples


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def apply_history(merged: list[dict], history: dict, now: datetime) -> dict:
    """Git-tracked price history.

    * supplies `published` (= first seen) for sources that publish no date;
    * when no source gives an original price but we recorded a higher price
      for the same deal in the last HISTORY_DROP_DAYS, that price becomes
      old_price (a real drop we observed ourselves).
    """
    stamp = now.replace(microsecond=0).isoformat()
    today = now.date().isoformat()
    since = (now - timedelta(days=HISTORY_DROP_DAYS)).date().isoformat()
    for d in merged:
        h = history.setdefault(d["id"], {"title": d["title"], "first_seen": stamp, "prices": []})
        h["title"] = d["title"]
        h["last_seen"] = stamp
        pts = h["prices"]
        price = d.get("price")
        if d.get("old_price") is not None:
            d["ref"] = "source"           # reference price stated by the source
        if price is not None and d.get("old_price") is None:
            earlier = [p for day, p in pts if since <= day < today]
            if earlier and max(earlier) > price:
                candidate = dict(d, old_price=max(earlier))
                if validation.sane(candidate)[0]:  # same rules as a source's old price
                    d["old_price"] = candidate["old_price"]
                    d["ref"] = "history"   # a higher price we recorded ourselves
                    validation.clean(d)
        if price is not None:
            if pts and pts[-1][0] == today:
                pts[-1][1] = min(pts[-1][1], price)
            else:
                pts.append([today, price])
            del pts[:-HISTORY_MAX_POINTS]
        d["seen_days"] = len(pts)
        if not d.get("published"):
            d["published"] = h["first_seen"]
    cutoff = (now - timedelta(days=HISTORY_KEEP_DAYS)).isoformat()
    return {k: v for k, v in history.items() if v.get("last_seen", v["first_seen"]) >= cutoff}


def check_images(deals: list[dict], cache: dict, now: datetime, started: float) -> tuple[int, int]:
    """Drop hotlinks the image host forbids. Verdicts are cached per image URL
    (data/images.json) and re-checked after IMAGE_RECHECK_DAYS, so a daily run
    only checks new images. New images are checked host by host in turn
    (round-robin), so the per-host pause overlaps. Images not checked within
    the time budget are dropped today and checked on the next run.
    Returns (checked now, dropped)."""
    today = now.date()

    def fresh(url: str) -> bool:
        hit = cache.get(url)
        return bool(hit) and (today - datetime.fromisoformat(hit[1]).date()).days < IMAGE_RECHECK_DAYS

    by_host: dict[str, list[str]] = {}
    for url in dict.fromkeys(d["img"] for d in deals if d.get("img")):
        if not fresh(url):
            by_host.setdefault(urlsplit(url).netloc, []).append(url)
    queues = list(by_host.values())
    pending = [q[i] for i in range(max(map(len, queues), default=0)) for q in queues if i < len(q)]

    checked = 0
    for url in pending:
        if time.monotonic() - started > DEADLINE_SECONDS:
            break
        ok, why = http_client.image_embeddable(url)
        checked += 1
        cache[url] = [ok, today.isoformat()]
        if not ok:
            log.info("image dropped (%s): %s", why, url[:100])

    dropped = 0
    for d in deals:
        url = d.get("img")
        if url and not (fresh(url) and cache[url][0]):
            d["img"] = None
            dropped += 1
    stale = (today - timedelta(days=30)).isoformat()
    for url in [u for u, (_, day) in cache.items() if day < stale]:
        del cache[url]
    return checked, dropped


def _row(d: dict) -> str:
    old = "—" if d.get("old_price") is None else f"{d['old_price']:.2f}"
    drop = "" if d.get("drop") is None else f"-{d['drop']}%"
    return (f"  {d['price']:>9.2f}  {old:>10}  {drop:>5}  {d['category'][:14]:<14} "
            f"{', '.join(d['sources'])[:22]:<22} {d['title'][:70]}")


def audit(merged: list[dict], cross: list[dict], invalid_examples: dict[str, list[dict]]) -> None:
    """--audit: samples to check by eye (prices as the deal will show them)."""
    header = f"  {'τιμή':>9}  {'παλιά':>10}  {'drop':>5}  {'κατηγορία':<14} {'πηγή':<22} τίτλος"
    with_old = [d for d in merged if d.get("old_price") is not None]
    print(f"\n--audit: 20 τυχαίες (από {len(with_old)} με παλιά τιμή)")
    print(header)
    for d in random.sample(with_old, min(20, len(with_old))):
        print(_row(d))
    print("\n--audit: οι 20 μεγαλύτερες εκπτώσεις")
    print(header)
    biggest = sorted(with_old, key=lambda d: ((d["old_price"] - d["price"]) / d["old_price"]), reverse=True)
    for d in biggest[:20]:
        print(_row(d))
    print("\n--audit: απορρίψεις validation, έως 4 παραδείγματα ανά λόγο")
    for reason, items in invalid_examples.items():
        print(f"  [{reason}]")
        for d in items[:4]:
            old = "—" if d.get("old_price") is None else d["old_price"]
            print(f"     {d.get('price')!s:>9}  {old!s:>10}  {', '.join(d['sources'])[:14]:<14} {d['title'][:70]}")
    print(f"\n--audit: ενώθηκαν από 2+ site ({len(cross)})")
    for d in cross[:20]:
        print(_row(d))


def strip(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in INTERNAL_FIELDS}


def split_free(lists: list[dict], by_id: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """The public file carries the first FREE_N of every list and, per list,
    only the NUMBER of further (Premium) deals. Premium deals themselves are
    never written to a published file."""
    out, ids = [], []
    for entry in lists:
        subs = []
        for sub in entry["subcategories"]:
            subs.append({"name": sub["name"], "top": sub["top"][:rank.FREE_N],
                         "locked": max(0, len(sub["top"]) - rank.FREE_N)})
            ids += sub["top"][:rank.FREE_N]
        out.append({"name": entry["name"], "top": entry["top"][:rank.FREE_N],
                    "locked": max(0, len(entry["top"]) - rank.FREE_N), "subcategories": subs})
        ids += entry["top"][:rank.FREE_N]
    seen, public = set(), []
    for i in ids:
        if i not in seen:
            seen.add(i)
            public.append(by_id[i])
    return out, public


def source_status(now, status, raw, invalid, valid, merged, eligible, rejected, all_tree, tree, lists) -> dict:
    """Source monitoring: which sources work, how many deals each stage keeps,
    and which categories have too few qualifying deals."""
    gaps = []
    for cat, subs in all_tree.items():
        if cat not in categories.MAIN_ORDER:
            continue
        for sub in subs:
            n = tree.get(cat, {}).get(sub, 0)
            if n < rank.TOP_N:
                gaps.append({"category": cat, "subcategory": sub, "qualifying": n, "target": rank.TOP_N})
    for cat in categories.MAIN_ORDER:
        if cat not in tree:
            gaps.append({"category": cat, "subcategory": None, "qualifying": 0, "target": rank.TOP_N})
    return {
        "updated": now.replace(microsecond=0).isoformat(),
        "sources": status,
        "pipeline": {
            "found": len(raw),
            "rejected_invalid": sum(invalid.values()),
            "rejected_invalid_reasons": dict(invalid.most_common()),
            "valid": len(valid),
            "duplicates_merged": len(valid) - len(merged),
            "unique": len(merged),
            "eligible": len(eligible),
            "not_selected_reasons": dict(rejected.most_common()),
        },
        "coverage_gaps": sorted(gaps, key=lambda g: (g["qualifying"], g["category"])),
    }


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="write nothing, only print statistics")
    ap.add_argument("--debug", action="store_true", help="save downloaded pages to /tmp/prosfores-debug/")
    ap.add_argument("--only", help="comma-separated source names (default: all)")
    ap.add_argument("--audit", action="store_true", help="print 20 random and the 20 largest discounts, rejected examples, cross-site merges")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    http_client.configure(debug=args.debug)
    if "set PROSFORES_CONTACT" in http_client.USER_AGENT:
        log.warning("PROSFORES_CONTACT is not set; the User-Agent has no contact address")

    names = ORDER
    if args.only:
        names = [n.strip() for n in args.only.split(",") if n.strip()]
        unknown = set(names) - set(ORDER)
        if unknown:
            ap.error(f"unknown source(s): {', '.join(sorted(unknown))}. Known: {', '.join(ORDER)}")

    started = time.monotonic()
    now = datetime.now(rank.ATHENS)
    raw, status = run_sources(names, started)
    valid, invalid, invalid_examples = validate(raw)

    merged = rank.merge(valid)
    history = load_json(HISTORY_PATH, {})
    history = apply_history(merged, history, now)
    lists, shown, rejected, eligible, tree = rank.select_lists(merged, now)
    all_tree = categories.build_tree(merged)

    elapsed = time.monotonic() - started
    ok_sources = [s for s in status if s["ok"]]
    by_id = {d["id"]: d for d in shown}
    print()
    print("=" * 72)
    print(f"Πηγές OK: {len(ok_sources)}/{len(status)}   requests: {http_client.client().requests}   χρόνος: {elapsed:.0f}s")
    for s in status:
        mark = "✓" if s["ok"] else "✗"
        print(f"  {mark} {s['source']:<12} {s['count']:>4}" + ("" if s["ok"] else f"   {s['error']}"))
    print(f"Βρέθηκαν:            {len(raw)}")
    print(f"Απορρίφθηκαν από το validation (πριν το merge): {sum(invalid.values())}")
    for reason, n in invalid.most_common():
        print(f"  {n:>5}  {reason}")
    print(f"Πέρασαν το validation: {len(valid)}")
    cross = [d for d in merged if d["source_count"] > 1]
    print(f"Ενώθηκαν διπλότυπα:  {len(valid) - len(merged)}  (μοναδικές μετά το merge: {len(merged)}, "
          f"από τις οποίες {len(cross)} σε 2+ site)")
    print(f"Πέρασαν το κατώφλι:  {len(eligible)}")
    for reason, n in rejected.most_common():
        print(f"  {n:>5}  {reason}")
    print(f"Εμφανίζονται:        {len(shown)}  (top {rank.TOP_N} ανά κατηγορία και υποκατηγορία)")
    print("=" * 72)
    print("Δέντρο κατηγοριών  (σύνολο μετά το merge / πέρασαν το κατώφλι)")
    for cat, subs in all_tree.items():
        ok_subs = tree.get(cat, {})
        print(f"{cat:<28} {sum(subs.values()):>5} / {sum(ok_subs.values()):<5}")
        for sub, n in subs.items():
            print(f"   └ {sub:<30} {n:>4} / {ok_subs.get(sub, 0)}")
    print("=" * 72)
    for entry in lists:
        best = by_id[entry["top"][0]]
        print(f"{entry['name']:<28} #1 {best['score']:>5}  {best['title'][:48]}")
    if args.audit:
        audit(merged, cross, invalid_examples)

    if not ok_sources:
        log.error("no source returned data; keeping the previous deals.json")
        return 1
    if args.dry_run:
        print("\n--dry-run: δεν γράφτηκε τίποτα.")
        return 0

    image_cache = load_json(IMAGES_PATH, {})
    checked, dropped = check_images(shown, image_cache, now, started)
    log.info("images: %d checked now, %d without image (host forbids hotlinking / not verified), %d shown",
             checked, dropped, sum(1 for d in shown if d.get("img")))

    public_lists, public = split_free(lists, by_id)
    write_json(DEALS_PATH, {
        "updated": now.replace(microsecond=0).isoformat(),
        "stats": {
            "found": len(raw),
            "invalid": sum(invalid.values()),
            "merged_duplicates": len(valid) - len(merged),
            "unique": len(merged),
            "eligible": len(eligible),
            "shown": len(shown),
            "public": len(public),
            "top_n": rank.TOP_N,
            "free_n": rank.FREE_N,
        },
        "sources": status,
        "lists": public_lists,
        "deals": [strip(d) for d in public],
    })
    write_json(PREMIUM_PATH, {"updated": now.replace(microsecond=0).isoformat(),
                              "lists": lists, "deals": [strip(d) for d in shown]})
    write_json(TREE_PATH, tree)
    write_json(STATUS_PATH, source_status(now, status, raw, invalid, valid, merged, eligible, rejected, all_tree, tree, lists))
    write_json(HISTORY_PATH, history)
    write_json(IMAGES_PATH, image_cache)
    log.info("wrote %s (%d deals in %d categories), %s (%d ids), %s (%d images); total %.0fs",
             DEALS_PATH.name, len(shown), len(lists), HISTORY_PATH.name, len(history),
             IMAGES_PATH.name, len(image_cache), time.monotonic() - started)
    return 0


if __name__ == "__main__":
    sys.exit(main())
