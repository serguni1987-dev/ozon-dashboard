"""Акции Ozon: чтение участия товаров и безопасный вывод из акций (просмотр, журнал, сверка)."""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from .ozon_client import OzonError

PAGE = 100
BATCH = 1000
PAGES_MAX = 2000
CURRENCY = "RUB"
SCOPE_PROBLEM, SCOPE_ALL = "problem", "all"
TARGET_MARGIN = 0.10


def money(value):
    """Сумма из {"amount": "123", "currency": "RUB"} или числа; 0.0, если не разобрать."""
    if isinstance(value, dict):
        value = value.get("amount")
    try:
        number = float(str(value).replace("\xa0", "").replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def api_get(client, path):
    req = urllib.request.Request(client.base + path, method="GET",
                                 headers={"Client-Id": client.client_id, "Api-Key": client.api_key})
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace")
        raise OzonError(f"HTTP {exc.code} {path}: {text}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise OzonError(f"Network {path}: {exc}") from exc


def list_actions(client, getter=api_get):
    """Акции Ozon, в которых магазин участвует (GET /v1/actions)."""
    data = getter(client, "/v1/actions")
    result = data.get("result") if isinstance(data, dict) else None
    if not isinstance(result, list) or any(not isinstance(a, dict) for a in result):
        raise OzonError("Неверный ответ /v1/actions")
    return [a for a in result if a.get("is_participating") is not False]


def products_of(client, action_id):
    """Все товары акции (POST /v2/actions/products, постранично по last_id); неполный ответ не прячется."""
    out, last, seen = [], "", set()
    for _ in range(PAGES_MAX):
        data = client._post("/v2/actions/products", {"action_id": int(action_id), "limit": PAGE, "last_id": last})
        products = data.get("products") if isinstance(data, dict) else None
        if not isinstance(products, list) or any(not isinstance(p, dict) for p in products):
            raise OzonError(f"Неверный ответ /v2/actions/products, акция {action_id}")
        out.extend(products)
        nxt = str(data.get("last_id") or "")
        if len(products) < PAGE or not nxt:
            return out
        if nxt == last or nxt in seen:
            raise OzonError(f"Повторный курсор в акции {action_id}")
        seen.add(nxt)
        last = nxt
    raise OzonError(f"Слишком много страниц в акции {action_id}")


def read_participation(client, getter=api_get):
    """[(акция, товар)] по всем акциям, где есть участие."""
    pairs = []
    for action in list_actions(client, getter):
        for product in products_of(client, action["id"]):
            pairs.append((action, product))
    return pairs


def offers_by_pid(client, pids):
    """{product_id: артикул} через /v5/product/info/prices."""
    found, ids = {}, sorted({int(p) for p in pids})
    for start in range(0, len(ids), BATCH):
        chunk = [str(p) for p in ids[start:start + BATCH]]
        cursor = ""
        for _ in range(50):
            data = client._post("/v5/product/info/prices", {
                "cursor": cursor, "filter": {"product_id": chunk, "visibility": "ALL"}, "limit": BATCH})
            items = data.get("items") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise OzonError("Неверный ответ /v5/product/info/prices")
            for item in items:
                found[int(item.get("product_id"))] = str(item.get("offer_id") or "")
            cursor = str(data.get("cursor") or "")
            if not cursor or not items:
                break
    return found


def ozon_stocks(client, offers):
    """{артикул: остаток на Ozon (все схемы, present)} через /v4/product/info/stocks."""
    stock, offers = {}, sorted({o for o in offers if o})
    for start in range(0, len(offers), 500):
        chunk = offers[start:start + 500]
        cursor = ""
        for _ in range(50):
            data = client._post("/v4/product/info/stocks", {
                "cursor": cursor, "filter": {"offer_id": chunk, "visibility": "ALL"}, "limit": BATCH})
            items = data.get("items") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise OzonError("Неверный ответ /v4/product/info/stocks")
            for item in items:
                stock[item.get("offer_id")] = sum(int(s.get("present") or 0) for s in item.get("stocks") or [])
            cursor = str(data.get("cursor") or "")
            if not cursor or not items:
                break
    return stock


def build_rows(pairs, offers, econ=None, stocks=None):
    """Строки таблицы. econ: {артикул: {cost, fixed, rates}} (rates в %, вместе с общими расходами)."""
    rows = []
    for action, product in pairs:
        pid = int(product.get("id"))
        offer = offers.get(pid, "")
        price, act, limit = money(product.get("price")), money(product.get("action_price")), money(product.get("min_seller_price"))
        site = money((product.get("website_prices") or {}).get("price"))
        e = (econ or {}).get(offer)
        profit = None
        if e and act > 0 and e.get("cost") and e.get("rates") is not None:
            profit = round(act * (1 - float(e["rates"]) / 100.0) - float(e.get("fixed") or 0.0) - float(e["cost"]), 0)
        break_even = target_price = None
        if e and e.get("cost") and e.get("rates") is not None:
            unit_cost = float(e.get("fixed") or 0.0) + float(e["cost"])
            share = 1 - float(e["rates"]) / 100.0
            if share > 0:
                break_even = round(unit_cost / share, 0)
            if share - TARGET_MARGIN > 0:
                target_price = round(unit_cost / (share - TARGET_MARGIN), 0)
        verdict = ""
        if act > 0 and break_even is not None:
            verdict = "loss" if act < break_even else ("ok" if target_price is not None and act >= target_price else "thin")
        rows.append({
            "action_id": int(action["id"]), "action": action.get("title") or "", "type": action.get("action_type") or "",
            "add_mode": product.get("add_mode") or "", "offer_id": offer, "product_id": pid,
            "base_price": price, "action_price": act, "max_action_price": money(product.get("max_action_price")),
            "discount_pct": round((1 - act / price) * 100.0, 1) if price > 0 and act > 0 else 0.0,
            "limit": limit, "site_price": site, "below_limit": bool(act and limit and act < limit),
            "cost": e.get("cost") if e else None, "profit": profit, "loss": profit is not None and profit < 0,
            "ozon_stock": (stocks or {}).get(offer) if stocks is not None else None,
            "min_stock": product.get("min_stock"), "auto_add_dates": list(action.get("auto_add_dates") or []),
            "end": action.get("date_end") or "",
            "break_even": break_even, "target_price": target_price, "verdict": verdict,
            "margin_pct": round(profit / act * 100.0, 1) if profit is not None and act > 0 else None,
            "estimate": bool(e and e.get("estimate")),
        })
    rows.sort(key=lambda r: (r["profit"] is None, r["profit"] or 0.0, r["offer_id"]))
    return rows


def pick(rows, action_ids=None, scope=SCOPE_PROBLEM, only_stock=False, count=0):
    """Что убирать. «Проблемные» — со скидкой в акции и ниже ограничения или в убыток; «Все» требует выбранных акций."""
    ids = set(action_ids or [])
    if scope == SCOPE_ALL and not ids:
        return []
    chosen = [r for r in rows if not ids or r["action_id"] in ids]
    if scope == SCOPE_PROBLEM:
        chosen = [r for r in chosen if r["discount_pct"] > 0 and (r["below_limit"] or r["loss"])]
    if only_stock:
        chosen = [r for r in chosen if (r.get("ozon_stock") or 0) > 0]
    return chosen[:count] if count else chosen


def membership(client, action_ids):
    return {aid: {int(p.get("id")) for p in products_of(client, aid)} for aid in sorted(set(action_ids))}


def _body(response):
    if isinstance(response, dict) and isinstance(response.get("result"), dict):
        return response["result"]
    return response if isinstance(response, dict) else {}


def _ids(values):
    out = set()
    for value in values or []:
        try:
            out.add(int(value))
        except (TypeError, ValueError):
            continue
    return out


def journal_entries(removed, journal):
    """Записи общего журнала: товары, убранные из акций (подтверждено повторным чтением)."""
    name = Path(journal).name if journal else ""
    return [{"sku": r.get("offer_id") or str(r.get("product_id")), "field": "promo",
             "old": f"в акции «{r.get('action', '')}», цена участия {r.get('action_price')}",
             "new": "убран из акции", "source": "manual",
             "comment": "Пульт: Акции Ozon" + (f"; журнал {name}" if name else "")} for r in removed]


def remove_products(client, rows, folder, reader=None, pause=3):
    """Убирает товары из акций: v2 deactivate, затем update с ценой выше лимита акции, затем отмена автодобавления.
    Журнал пишется до отправки; после записи состав акций читается заново."""
    reader = reader or membership
    groups = {}
    for row in rows:
        groups.setdefault(row["action_id"], {})[int(row["product_id"])] = row
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    journal = folder / f"actions_remove_{datetime.now():%Y%m%d_%H%M%S}.json"
    record = {"before": rows, "calls": []}
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    errors, rejected = [], []

    def call(path, payload):
        try:
            response = client._post(path, payload)
        except OzonError as exc:
            errors.append(f"{path}: {exc}")
            record["calls"].append({"path": path, "payload": payload, "error": str(exc)})
            return {}
        record["calls"].append({"path": path, "payload": payload, "response": response})
        return _body(response)

    for aid, items in groups.items():
        left = set(items)
        ids = sorted(left)
        for start in range(0, len(ids), BATCH):
            body = call("/v2/actions/products/deactivate", {"action_id": aid, "product_ids": ids[start:start + BATCH]})
            left -= _ids(body.get("product_ids"))
        if left:
            payload = {"action_id": aid, "products": [{
                "product_id": pid,
                "action_price": {"amount": str(int(max(items[pid]["base_price"], items[pid]["max_action_price"] + 1))),
                                 "currency": CURRENCY},
                "stock": int(items[pid].get("min_stock") or 1)} for pid in sorted(left)]}
            body = call("/v1/actions/products/update", payload)
            left -= _ids(body.get("deactivated_product_ids"))
            rejected.extend(body.get("rejected") or [])
        auto = [pid for pid in sorted(left) if items[pid]["add_mode"] == "AUTO" and items[pid]["auto_add_dates"]]
        for date_value in sorted({d for pid in auto for d in items[pid]["auto_add_dates"]}):
            call("/v2/actions/auto-add/products/delete",
                 {"action_id": aid, "auto_add_date": date_value, "product_ids": auto})
    if pause:
        time.sleep(pause)
    try:
        after = reader(client, groups)
    except Exception as exc:
        errors.append(f"Не удалось перечитать акции после записи: {exc}")
        after = None
    still = [] if after is None else [r for r in rows if int(r["product_id"]) in after.get(r["action_id"], set())]
    removed = [] if after is None else [r for r in rows if r not in still]
    record.update({"after_removed": [r["offer_id"] for r in removed], "after_still_in": [r["offer_id"] for r in still],
                   "rejected": rejected, "errors": errors, "verified": after is not None})
    journal.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"sent": len(rows), "removed": removed, "still_in": still, "rejected": rejected,
            "errors": errors, "verified": after is not None, "journal": str(journal)}
