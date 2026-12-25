"""Pilot writer for the minimum-price limit. Dry run by default; --apply needs --confirm."""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from .update_min_prices import _positive, build_floor_plan, fill_missing_offers

log = logging.getLogger(__name__)

CONFIRM_PHRASE = "WRITE-MIN-PRICE"
MAX_APPLY = 5
MIN_SHARE = 0.5
BATCH = 50


def read_price_cards(client, offer_ids):
    """Price, old price and current min price per offer; incomplete reads raise."""
    from .auto_repricer import _read_chunk
    cards = {}
    offers = list(dict.fromkeys(offer_ids))
    for offset in range(0, len(offers), 1000):
        chunk = offers[offset:offset + 1000]
        for item in _read_chunk(client, chunk):
            offer = item.get("offer_id")
            block = item.get("price") or {}
            price = _positive(block.get("price"))
            if offer in chunk and price is not None:
                if offer in cards:
                    raise ValueError("Duplicate offer in price response")
                cards[offer] = {"price": price,
                                "old_price": _positive(block.get("old_price")) or 0.0,
                                "min_price": _positive(block.get("min_price")) or 0.0}
    return cards


def build_apply_items(plan, cards, offers):
    """API items for the requested offers plus skipped (offer, reason); unsafe rows are skipped."""
    by_offer = {task["offer_id"]: task for task in plan}
    items, skipped = [], []
    for offer in offers:
        task, card = by_offer.get(offer), cards.get(offer)
        if task is None or card is None:
            skipped.append((offer, "not in settable plan"))
            continue
        price, old, minimum = card["price"], card["old_price"], task["min_price"]
        if not (float(price).is_integer() and float(old).is_integer()):
            skipped.append((offer, "price or old_price is not whole rubles"))
        elif minimum > price or (minimum == price and not task.get("capped")):
            skipped.append((offer, "min_price is not below price"))
        elif minimum < price * MIN_SHARE:
            skipped.append((offer, "min_price is below 50% of price"))
        else:
            items.append({"offer_id": offer, "price": str(int(price)),
                          "old_price": str(int(old)), "min_price": str(int(minimum)),
                          "min_price_for_auto_actions_enabled": True})
    return items, skipped


def select_offers(plan, cards, scope):
    """Offers to write: scope raise = only where an existing limit goes up; all = every change."""
    chosen = []
    for task in plan:
        card = cards.get(task["offer_id"])
        if card is None:
            continue
        now, new = card["min_price"], task["min_price"]
        if new == now:
            continue
        raises = 0 < now < card["price"] and new > now
        if scope == "all" or raises:
            chosen.append(task["offer_id"])
    return chosen


def _load_floors():
    import gspread
    from google.oauth2.service_account import Credentials
    from . import config, settings, unit_core
    from .finance_core import tax_settings

    path = Path(config.DB_PATH).resolve()
    if not path.is_file():
        raise ValueError("Database does not exist")
    credentials = Credentials.from_service_account_file(str(config.CREDENTIALS),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    sheet = gspread.authorize(credentials).open_by_key(config.SHEET_ID)
    today = date.today()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        cur = conn.cursor()
        eco = unit_core.sku_economics(cur, f"{today.year}-01-01", (today + timedelta(days=1)).isoformat())
        floors = unit_core.min_prices(cur, eco, tax_settings(sheet), settings.unit_params(sheet))
        mapping = {}
        for sku, offer in cur.execute("SELECT ozon_sku, offer_id FROM sku_map WHERE offer_id IS NOT NULL AND offer_id != ''"):
            sku = int(sku)
            if sku in mapping and mapping[sku] != offer:
                raise ValueError("Ambiguous SKU mapping")
            mapping[sku] = offer
        extra = fill_missing_offers(conn, mapping, floors)
        mapping.update(extra)
        log.info("sku_map extended from products: %s", len(extra))
    return floors, mapping, path.parent


def cap_plan(plan, cards, floors, mapping):
    """Tasks for offers outside the settable plan: keep a safe limit, otherwise cap it at the price."""
    have = {task["offer_id"] for task in plan}
    sku_of = {offer: sku for sku, offer in mapping.items()}
    extra = []
    for offer, card in sorted(cards.items()):
        if offer in have:
            continue
        direct = _positive((floors.get(sku_of.get(offer)) or {}).get("min_direct"))
        now = card["min_price"]
        keep = 0 < now <= card["price"] and (direct is None or now >= direct)
        extra.append({"offer_id": offer, "min_price": now if keep else card["price"], "capped": True})
    return plan + extra


def run(offers, send, scope=None, expect=None, include=None):
    from .ozon_client import OzonClient

    floors, mapping, app_dir = _load_floors()
    client = OzonClient()
    cards = read_price_cards(client, list(mapping.values()))
    plan, _blocked = build_floor_plan(floors, mapping, {o: c["price"] for o, c in cards.items()})
    plan = cap_plan(plan, cards, floors, mapping)
    if scope:
        offers = select_offers(plan, cards, scope)
        if include:
            offers = list(dict.fromkeys(offers + [o for o in include if o in cards]))
    items, skipped = build_apply_items(plan, cards, offers)
    if expect is not None and len(items) != expect:
        log.error("Plan has %s items to send, expected %s; nothing sent", len(items), expect)
        return 1
    for offer, reason in skipped:
        log.warning("%s: skipped, %s", offer, reason)
    for item in items:
        card = cards[item["offer_id"]]
        log.info("%s: price %s, old_price %s, min_price %.0f -> %s%s", item["offer_id"], item["price"],
                 item["old_price"], card["min_price"], item["min_price"], "" if send else " (NOT SENT)")
    if not items:
        log.error("Nothing to send")
        return 1
    if not send:
        log.info("Dry run: requests to change prices or protection: 0")
        return 0
    folder = app_dir / "logs"
    folder.mkdir(exist_ok=True)
    journal = folder / f"min_price_apply_{datetime.now():%Y%m%d_%H%M%S}.json"
    record = {"before": {i["offer_id"]: cards[i["offer_id"]] for i in items}, "payload": items}
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    response, rows = [], []
    for start in range(0, len(items), BATCH):
        part = client.update_prices(items[start:start + BATCH])
        response.append(part)
        chunk = part.get("result") if isinstance(part, dict) else None
        if chunk is None:
            rows = None
            break
        rows.extend(chunk)
    failed = [row for row in (rows or []) if not row.get("updated")]
    time.sleep(5)
    after = read_price_cards(client, [i["offer_id"] for i in items])
    problems = []
    for item in items:
        got, was = after.get(item["offer_id"]), cards[item["offer_id"]]
        if (not got or got["min_price"] != float(item["min_price"])
                or got["price"] != was["price"] or got["old_price"] != was["old_price"]):
            problems.append(item["offer_id"])
    record.update({"response": response, "after": after, "problems": problems})
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Sent: %s; rejected: %s; mismatches after readback: %s; journal: %s",
             len(items), len(failed), problems, journal)
    for row in failed:
        log.error("Rejected: %s", row)
    return 1 if rows is None or failed or problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offers", default="", help="Comma-separated offer_id list")
    parser.add_argument("--scope", choices=["raise", "all"], help="Whole plan: raise = only limits that go up")
    parser.add_argument("--expect", type=int, help="Required with --scope --apply: previewed number of items")
    parser.add_argument("--include-file", help="JSON list of offer_ids to rewrite even if the limit is unchanged")
    parser.add_argument("--apply", action="store_true", help="Send to Ozon; needs --confirm")
    parser.add_argument("--confirm", default="", help=f"Must equal {CONFIRM_PHRASE} for --apply")
    args = parser.parse_args(argv)
    offers = list(dict.fromkeys(x.strip() for x in args.offers.split(",") if x.strip()))
    if args.scope:
        if offers:
            parser.error("--scope cannot be combined with --offers")
        if args.apply and args.expect is None:
            parser.error("--scope with --apply needs --expect N equal to the previewed count")
    elif not offers or len(offers) > MAX_APPLY:
        parser.error(f"--offers needs 1..{MAX_APPLY} offer_id")
    if args.apply and args.confirm != CONFIRM_PHRASE:
        parser.error(f"--apply is BLOCKED without --confirm {CONFIRM_PHRASE}")
    include = None
    if args.include_file:
        if not args.scope:
            parser.error("--include-file needs --scope")
        include = json.loads(Path(args.include_file).read_text(encoding="utf-8"))
    return run(offers, send=args.apply, scope=args.scope, expect=args.expect, include=include)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")
    raise SystemExit(main())