"""Базовые цены из себестоимости costs_all.csv (через базу Пульта). Просмотр и запись с журналом и проверкой."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

CONFIRM = "WRITE-BASE-PRICE"
BATCH = 50
MAX_RISE = 4.0
MIN_SHARE = 0.5
MIN_DENOM = 0.10
KEEP, UPDATE, SKIP = "keep", "update", "skip"
ORDER = (UPDATE, KEEP, SKIP)


def _num(value):
    try:
        number = float(str(value).replace("\xa0", "").replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _day(value):
    s = (value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    m = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", s)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def parse_costs_csv(text, today):
    """{offer_id: {cost, sku, since}} — действующая на today себестоимость, как её считает load_costs."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=";")
    header = [h.strip().lower() for h in next(reader, [])]
    idx = {h: i for i, h in enumerate(header)}
    for need in ("offer_id", "sku", "cost_price"):
        if need not in idx:
            raise ValueError(f"В costs_all.csv нет колонки {need}")

    def get(row, name):
        i = idx.get(name)
        return row[i].strip() if i is not None and i < len(row) else ""

    out = {}
    for row in reader:
        offer = get(row, "offer_id")
        if not offer:
            continue
        cost, since = _num(get(row, "cost_price")), _day(get(row, "date_from")) or "2026-01-01"
        new, new_day = _num(get(row, "cost_price_new")), _day(get(row, "date_from_new"))
        if new > 0 and new_day and since < new_day <= today:
            cost, since = new, new_day
        if cost <= 0:
            continue
        sku = get(row, "sku")
        out[offer] = {"cost": cost, "sku": int(sku) if sku.isdigit() else None, "since": since}
    return out


def read_db_costs(db_path, today):
    """{sku: себестоимость} из product_cost_history на today — так её читают отчёты."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        rows = con.execute("""SELECT sku, cost_price FROM product_cost_history
            WHERE (sku, date_from) IN (SELECT sku, MAX(date_from) FROM product_cost_history
                                       WHERE date_from <= ? GROUP BY sku)""", (today,)).fetchall()
    out = {}
    for sku, cost in rows:
        try:
            out[int(sku)] = float(cost)
        except (TypeError, ValueError):
            continue
    return out


def stale_costs(costs, db_costs):
    """Артикулы, где costs_all.csv и база Пульта расходятся (нужен load_costs)."""
    return sorted(o for o, c in costs.items()
                  if c["sku"] is not None and abs(db_costs.get(c["sku"], 0.0) - c["cost"]) > 0.005)


def parse_supplier_csv(raw):
    """{артикул: {price, amount}} из выгрузки поставщика (CSV с «;», utf-8 или cp1251)."""
    text = None
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Не удалось определить кодировку файла")
    reader = csv.reader(io.StringIO(text), delimiter=";")
    header = [cell.split(" : ")[0].strip() for cell in next(reader, [])]
    index = {name: i for i, name in enumerate(header)}
    for need in ("code_1c", "price", "amount"):
        if need not in index:
            raise ValueError(f"В файле нет колонки {need}")
    last = max(index["code_1c"], index["price"], index["amount"])
    out = {}
    for row in reader:
        if len(row) <= last:
            continue
        offer, price = row[index["code_1c"]].strip(), _num(row[index["price"]])
        if offer and price > 0:
            out[offer] = {"price": price, "amount": _num(row[index["amount"]])}
    return out


def price_for(cost, logistics, rates_pct, margin_pct):
    denom = 1 - (rates_pct + margin_pct) / 100.0
    if cost <= 0 or denom < MIN_DENOM:
        return None
    return float(math.ceil(round((cost + logistics) / denom, 2)))


def _margin(price, cost, logistics, rates_pct):
    return round((price * (1 - rates_pct / 100.0) - logistics - cost) / price * 100.0, 1)


def live_card(item):
    price = item.get("price") or {}
    comm = item.get("commissions") or {}
    pcts = [float(comm[k]) for k in ("sales_percent_fbo", "sales_percent_fbs") if comm.get(k) is not None]
    move = max(_num(comm.get("fbo_direct_flow_trans_max_amount")), _num(comm.get("fbs_direct_flow_trans_max_amount")))
    last = max(_num(comm.get("fbo_deliv_to_customer_amount")), _num(comm.get("fbs_deliv_to_customer_amount")))
    move_min = max(_num(comm.get("fbo_direct_flow_trans_min_amount")), _num(comm.get("fbs_direct_flow_trans_min_amount")))
    return {"price": _num(price.get("price")), "old_price": _num(price.get("old_price")),
            "min_price": _num(price.get("min_price")), "commission": max(pcts) if pcts else None,
            "logistics": move + last, "logistics_min": move_min + last, "index": str((item.get("price_indexes") or {}).get("color_index") or "")}


def read_cards(client, offers):
    from .auto_repricer import _read_chunk

    offers = list(dict.fromkeys(offers))
    cards = {}
    for start in range(0, len(offers), 1000):
        chunk = offers[start:start + 1000]
        for item in _read_chunk(client, chunk):
            offer = item.get("offer_id")
            if offer in chunk:
                cards[offer] = live_card(item)
    return cards


def plan_item(offer, live, costs, params, supplier=None, fixed=None, own=None):
    price, old = live.get("price") or 0.0, live.get("old_price") or 0.0
    sup = (supplier or {}).get(offer)
    rec = costs.get(offer)
    row = {"offer_id": offer, "action": SKIP, "note": "", "cost": rec["cost"] if rec else None,
           "price": price, "new_price": None, "change_pct": None, "old_price": old, "new_old_price": None,
           "limit": live.get("min_price") or 0.0, "new_limit": None, "margin_now": None, "margin_new": None,
           "margin_wholesale": None, "commission": live.get("commission"), "index": live.get("index", ""),
           "stock": sup["amount"] if sup else None,
           "supplier_retail": sup["price"] + params.get("ship", 365.0) if sup else None,
           "supplier_diff": None, "item": None}
    if rec is None:
        row["note"] = "нет себестоимости в costs_all.csv"
        return row
    cost = rec["cost"]
    if row["supplier_retail"] is not None:
        row["supplier_diff"] = round(cost - row["supplier_retail"], 2)
    comm = live.get("commission")
    mine = (own or {}).get(offer)
    row["basis"] = "факт" if mine else "план"
    fixed_val = mine["logistics"] if mine else (fixed or {}).get(offer)
    logistics = fixed_val if fixed_val is not None else (live.get("logistics") or 0.0)
    if price <= 0:
        row["note"] = "нет цены в Ozon"
        return row
    if comm is None:
        row["note"] = "Ozon не вернул комиссию"
        return row
    if fixed_val is None and logistics <= 0:
        row["note"] = "Ozon не вернул логистику"
        return row
    other = (mine["other_pct"] + params.get("tax_pct", 0.0)) if mine else params["other_pct"]
    rates = comm + other + params["overhead_pct"]
    new = price_for(cost, logistics, rates, params["margin"])
    floor = price_for(cost, logistics, rates, params["floor_margin"])
    if new is None or floor is None:
        row["note"] = "цену под маржу получить нельзя"
        return row
    ratio = old / price if old > 0 else 0.0
    if ratio < 1.1:
        ratio = 1.5
    new_old = float(math.ceil(round(new * ratio, 2)))
    limit = min(floor, new)
    row.update(new_price=new, change_pct=round((new / price - 1) * 100.0, 1), new_old_price=new_old, new_limit=limit,
               margin_now=_margin(price, cost, logistics, rates), margin_new=_margin(new, cost, logistics, rates))
    if sup:
        wholesale = round(sup["price"] * (1 - params["wholesale_pct"] / 100.0), 2)
        row["margin_wholesale"] = _margin(new, wholesale, logistics, rates)
    if new > price * (1 + MAX_RISE):
        row["note"] = "рост больше чем в 5 раз, нужно решение менеджера"
        return row
    if limit < new * MIN_SHARE:
        row["note"] = "ограничение для акций ниже 50% цены"
        return row
    if new == price and new_old == old and limit == row["limit"]:
        row["action"] = KEEP
        return row
    row["action"] = UPDATE
    row["item"] = {"offer_id": offer, "price": str(int(new)), "old_price": str(int(new_old)),
                   "min_price": str(int(limit)), "min_price_for_auto_actions_enabled": True}
    return row


def build_plan(live_map, costs, params, supplier=None, only_stock=False, fixed=None, own=None):
    rows = []
    for offer in sorted(live_map):
        sup = (supplier or {}).get(offer)
        if only_stock and (sup is None or sup["amount"] <= 0):
            continue
        rows.append(plan_item(offer, live_map[offer], costs, params, supplier, fixed, own))
    rows.sort(key=lambda r: (ORDER.index(r["action"]), r["offer_id"]))
    return rows


def _differs(card, want):
    return any(float(card.get(k) or 0.0) != float(want.get(k) or 0.0) for k in ("price", "old_price", "min_price"))


def journal_entries(items, before, result):
    """Записи общего журнала: цена, зачёркнутая цена и ограничение, подтверждённые чтением после записи."""
    failed = result.get("failed") or []
    if result.get("aborted") or not result.get("sent"):
        return []
    if any(not (isinstance(r, dict) and r.get("offer_id")) for r in failed):
        return []
    bad = set(result.get("problems") or []) | {r["offer_id"] for r in failed}
    name = Path(result["journal"]).name if result.get("journal") else ""
    comment = "Пульт: Базовая цена" + (f"; журнал {name}" if name else "")
    entries = []
    for item in items:
        offer = item["offer_id"]
        if offer in bad:
            continue
        old = before.get(offer) or {}
        for key in ("price", "old_price", "min_price"):
            was, now = old.get(key), float(item[key])
            if was is not None and float(was) == now:
                continue
            entries.append({"sku": offer, "field": key, "old": was, "new": now, "source": "manual", "comment": comment})
    return entries


def write_prices(client, items, before, folder, reader=None, pause=5):
    """Запись пачками. Если цены в Ozon изменились после просмотра, не пишет; после записи читает и сверяет."""
    reader = reader or read_cards
    offers = [i["offer_id"] for i in items]
    pre = reader(client, offers)
    aborted = [o for o in offers if o not in pre or _differs(pre[o], before[o])]
    if aborted:
        return {"sent": 0, "failed": [], "problems": [], "aborted": aborted, "journal": ""}
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    journal = folder / f"base_price_apply_{datetime.now():%Y%m%d_%H%M%S}.json"
    record = {"before": {o: before[o] for o in offers}, "payload": items}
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
    failed = [r for r in (rows or []) if not r.get("updated")] if rows is not None else [{"error": "bad response"}]
    if pause:
        time.sleep(pause)
    after = reader(client, offers)
    want = {i["offer_id"]: {"price": float(i["price"]), "old_price": float(i["old_price"]),
                            "min_price": float(i["min_price"])} for i in items}
    problems = [o for o in offers if o not in after or _differs(after[o], want[o])]
    record.update({"response": response, "after": after, "problems": problems})
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"sent": len(items), "failed": failed, "problems": problems, "aborted": [], "journal": str(journal)}