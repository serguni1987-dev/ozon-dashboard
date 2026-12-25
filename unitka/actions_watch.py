"""Ночной снимок акций: товары с ценой участия ниже ограничения или себестоимости, баннер для «Сегодня»."""
from __future__ import annotations

import argparse
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import actions_apply

log = logging.getLogger(__name__)

STALE_DAYS = 3
DDL_ROWS = """CREATE TABLE IF NOT EXISTS actions_watch (
    action_id INTEGER, action TEXT, offer_id TEXT, base_price REAL, action_price REAL,
    limit_price REAL, below_limit INTEGER, below_cost INTEGER)"""
DDL_META = "CREATE TABLE IF NOT EXISTS actions_watch_meta (fetched_at TEXT, total INTEGER)"


def flagged(pairs, offers, costs):
    """(проблемные строки, всего товаров в акциях). Проблемная: ниже ограничения или ниже себестоимости."""
    rows = []
    for r in actions_apply.build_rows(pairs, offers):
        cost = costs.get(r["offer_id"])
        below_cost = bool(cost and 0 < r["action_price"] < cost)
        if r["below_limit"] or below_cost:
            rows.append({"action_id": r["action_id"], "action": r["action"],
                         "offer_id": r["offer_id"] or str(r["product_id"]), "base_price": r["base_price"],
                         "action_price": r["action_price"], "limit": r["limit"],
                         "below_limit": int(r["below_limit"]), "below_cost": int(below_cost)})
    return rows, len(pairs)


def save_snapshot(con, rows, total, now):
    stamp = now.strftime("%Y-%m-%dT%H:%M:%S")
    with con:
        con.execute(DDL_ROWS)
        con.execute(DDL_META)
        con.execute("DELETE FROM actions_watch")
        con.execute("DELETE FROM actions_watch_meta")
        con.executemany("INSERT INTO actions_watch VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(r["action_id"], r["action"], r["offer_id"], r["base_price"], r["action_price"],
                          r["limit"], r["below_limit"], r["below_cost"]) for r in rows])
        con.execute("INSERT INTO actions_watch_meta VALUES (?, ?)", (stamp, total))
    return len(rows)


def summary(con, now):
    """None, если предупреждать не о чем; иначе {"level": "warning" | "error", "text": ...}."""
    try:
        meta = con.execute("SELECT fetched_at, total FROM actions_watch_meta").fetchone()
        rows = con.execute("SELECT action, offer_id, action_price, limit_price, below_limit, below_cost "
                           "FROM actions_watch ORDER BY below_cost DESC, (limit_price - action_price) DESC").fetchall()
    except sqlite3.OperationalError:
        return None
    if not meta:
        return None
    loaded = datetime.fromisoformat(meta[0]).replace(tzinfo=timezone.utc)
    if now - loaded > timedelta(days=STALE_DAYS):
        return {"level": "warning", "text": f"Акции Ozon не читались с {loaded:%d.%m.%Y}: ночное чтение не отработало. "
                                            "Проверьте страницу «Акции Ozon»."}
    if not rows:
        return None
    n_limit = sum(1 for r in rows if r[4])
    n_cost = sum(1 for r in rows if r[5])
    first = rows[0]
    example = f"{first[1]} в «{first[0]}»: цена участия {first[2]:.0f} ₽"
    if first[3]:
        example += f", ограничение {first[3]:.0f} ₽"
    text = (f"В акциях ниже вашего ограничения: {n_limit}, ниже себестоимости: {n_cost} (из {meta[1]} товаров в акциях). "
            f"Например, {example}. Ограничение не действует на распродажи неходовых товаров: проверьте страницу "
            f"«Акции Ozon» и выведите убыточные. Данные на {loaded:%d.%m.%Y}.")
    return {"level": "error" if n_cost else "warning", "text": text}


def _costs():
    from . import config
    con = sqlite3.connect(Path(config.DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return {o: float(c) for o, c in con.execute("SELECT offer_id, cost_price FROM products WHERE cost_price > 0")}
    finally:
        con.close()


def run(dry_run=False):
    from . import config
    from .ozon_client import OzonClient

    client = OzonClient()
    pairs = actions_apply.read_participation(client)
    offers = actions_apply.offers_by_pid(client, [p["id"] for _a, p in pairs]) if pairs else {}
    rows, total = flagged(pairs, offers, _costs())
    log.info("Actions: %s products, flagged: %s", total, len(rows))
    for r in rows[:10]:
        log.info("%s in %s: action price %.0f, limit %.0f, below limit %s, below cost %s", r["offer_id"], r["action"],
                 r["action_price"], r["limit"], r["below_limit"], r["below_cost"])
    if dry_run:
        return 0
    con = sqlite3.connect(str(config.DB_PATH), timeout=30)
    try:
        save_snapshot(con, rows, total, datetime.now(timezone.utc))
    finally:
        con.close()
    log.info("Actions snapshot saved")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Read and print, do not save")
    return run(parser.parse_args(argv).dry_run)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")
    raise SystemExit(main())
