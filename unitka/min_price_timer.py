"""Status and renewal of the 30-day minimum-price timer. Read-only unless --apply."""
from __future__ import annotations

import argparse
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .min_price_writer import _load_floors

log = logging.getLogger(__name__)

CONFIRM_PHRASE = "RENEW-TIMER"
CHUNK = 1000


def read_product_ids(client, offers):
    from .auto_repricer import _read_chunk
    found = {}
    offers = list(dict.fromkeys(offers))
    for start in range(0, len(offers), CHUNK):
        chunk = offers[start:start + CHUNK]
        for item in _read_chunk(client, chunk):
            offer, pid = item.get("offer_id"), item.get("product_id")
            block = item.get("price") or {}
            if offer in chunk and pid:
                found[offer] = {"product_id": int(pid), "min_price": float(block.get("min_price") or 0)}
    return found


def read_statuses(client, product_ids):
    statuses = {}
    ids = list(dict.fromkeys(product_ids))
    for start in range(0, len(ids), CHUNK):
        data = client._post("/v1/product/action/timer/status", {"product_ids": ids[start:start + CHUNK]})
        rows = data.get("statuses")
        if rows is None and isinstance(data.get("result"), dict):
            rows = data["result"].get("statuses")
        if not isinstance(rows, list):
            raise ValueError("Invalid timer status response")
        for row in rows:
            statuses[int(row["product_id"])] = row
    return statuses


def _parse(value):
    text = re.sub(r"\.\d+", "", value).replace("Z", "+00:00")
    return datetime.fromisoformat(text)


def classify(found, statuses, days, now):
    groups = {"ok": [], "renew": [], "inactive": []}
    for offer, info in sorted(found.items()):
        if info["min_price"] <= 0:
            continue
        status = statuses.get(info["product_id"]) or {}
        expired = status.get("expired_at") or ""
        entry = (offer, info["product_id"], expired)
        if not expired or not status.get("min_price_for_auto_actions_enabled"):
            groups["inactive"].append(entry)
        elif _parse(expired) - now <= timedelta(days=days):
            groups["renew"].append(entry)
        else:
            groups["ok"].append(entry)
    return groups


def limit_offers(con, mapped):
    """Артикулы с ограничением для акций: все из current_prices плюс известные писателю порогов."""
    rows = con.execute("SELECT offer_id FROM current_prices WHERE min_price > 0").fetchall()
    return sorted({r[0] for r in rows if r[0]} | {o for o in mapped if o})


def _all_limit_offers(mapped):
    import sqlite3
    from . import config
    con = sqlite3.connect(Path(config.DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return limit_offers(con, mapped)
    finally:
        con.close()


def _save_snapshot(groups):
    import sqlite3
    from . import config, limit_deadline
    con = sqlite3.connect(str(config.DB_PATH), timeout=30)
    try:
        return limit_deadline.save_snapshot(con, groups, datetime.now(timezone.utc))
    finally:
        con.close()


def _reactivate(client, inactive, app_dir, pause=3):
    """Продлевает таймер у неактивных, затем читает статусы; возвращает артикулы, которые остались неактивными."""
    ids = [pid for _o, pid, _e in inactive]
    folder = Path(app_dir) / "logs"
    folder.mkdir(exist_ok=True)
    journal = folder / f"min_price_reactivate_{datetime.now():%Y%m%d_%H%M%S}.json"
    record = {"inactive": inactive}
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    responses = []
    for start in range(0, len(ids), CHUNK):
        responses.append(client._post("/v1/product/action/timer/update",
                                      {"product_ids": [str(i) for i in ids[start:start + CHUNK]]}))
    if pause:
        time.sleep(pause)
    after = read_statuses(client, ids)
    problems = [offer for offer, pid, _e in inactive
                if not (after.get(pid) or {}).get("expired_at")
                or not (after.get(pid) or {}).get("min_price_for_auto_actions_enabled")]
    record.update({"responses": responses, "after": after, "problems": problems})
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Reactivated: %s; still inactive after readback: %s; journal: %s",
             len(ids) - len(problems), problems, journal)
    return problems


def run(days, send, inactive_out=None, save=False, reactivate=False):
    from .ozon_client import OzonClient

    _floors, mapping, app_dir = _load_floors()
    client = OzonClient()
    found = read_product_ids(client, _all_limit_offers(mapping.values()))
    statuses = read_statuses(client, [v["product_id"] for v in found.values()])
    groups = classify(found, statuses, days, datetime.now(timezone.utc))
    log.info("Timer ok: %s; to renew (within %s days): %s; inactive: %s",
             len(groups["ok"]), days, len(groups["renew"]), len(groups["inactive"]))
    for offer, _pid, expired in sorted(groups["ok"] + groups["renew"], key=lambda e: e[2])[:5]:
        log.info("Soonest expiry: %s until %s", offer, expired)
    for offer, _pid, _expired in groups["inactive"]:
        log.warning("%s: min price timer is inactive; rewrite the limit with min_price_writer", offer)
    if save:
        log.info("Timer snapshot saved: %s rows", _save_snapshot(groups))
    if inactive_out:
        Path(inactive_out).write_text(json.dumps([o for o, _p, _e in groups["inactive"]]), encoding="utf-8")
    if not send:
        log.info("Dry run: renewal requests sent: 0")
        return 0
    inactive_problems = _reactivate(client, groups["inactive"], app_dir) if reactivate and groups["inactive"] else []
    if not groups["renew"]:
        log.info("Nothing to renew")
        return 1 if inactive_problems else 0
    ids = [pid for _o, pid, _e in groups["renew"]]
    folder = app_dir / "logs"
    folder.mkdir(exist_ok=True)
    journal = folder / f"min_price_timer_{datetime.now():%Y%m%d_%H%M%S}.json"
    record = {"renew": groups["renew"]}
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    responses = []
    for start in range(0, len(ids), CHUNK):
        responses.append(client._post("/v1/product/action/timer/update",
                                      {"product_ids": [str(i) for i in ids[start:start + CHUNK]]}))
    time.sleep(3)
    after = read_statuses(client, ids)
    problems = [offer for offer, pid, expired in groups["renew"]
                if not (after.get(pid) or {}).get("expired_at")
                or _parse(after[pid]["expired_at"]) <= _parse(expired)]
    record.update({"responses": responses, "after": after, "problems": problems})
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Renewed: %s; not extended after readback: %s; journal: %s", len(ids), problems, journal)
    return 1 if problems or inactive_problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renew-within", type=int, default=7, help="Renew timers expiring within N days")
    parser.add_argument("--apply", action="store_true", help="Send renewals; needs --confirm")
    parser.add_argument("--confirm", default="", help=f"Must equal {CONFIRM_PHRASE} for --apply")
    parser.add_argument("--inactive-out", help="Write inactive offer_ids to this JSON file")
    parser.add_argument("--save", action="store_true", help="Save timer snapshot to the database for the Today page")
    parser.add_argument("--reactivate", action="store_true", help="Also extend the timer of inactive offers; needs --apply")
    args = parser.parse_args(argv)
    if args.reactivate and not args.apply:
        parser.error("--reactivate needs --apply")
    if not 1 <= args.renew_within <= 31:
        parser.error("--renew-within must be 1..31")
    if args.apply and args.confirm != CONFIRM_PHRASE:
        parser.error(f"--apply is BLOCKED without --confirm {CONFIRM_PHRASE}")
    return run(args.renew_within, args.apply, args.inactive_out, args.save, args.reactivate)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")
    raise SystemExit(main())