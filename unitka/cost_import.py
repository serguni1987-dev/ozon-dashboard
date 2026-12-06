"""costs_all.csv parsing and dry-run planning. Pure functions; no database writes."""
import csv
import io
import math
import re
from datetime import date, datetime

REQUIRED = ("sku", "cost_price")
DEFAULT_DATE = "2026-01-01"


class CostCsvError(ValueError):
    pass


def parse_date(value):
    s = (value or "").strip()
    if not s:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return date.fromisoformat(s).isoformat()
    if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", s):
        return datetime.strptime(s, "%d.%m.%Y").date().isoformat()
    raise ValueError("unsupported date format")


def parse_money(value):
    s = (value or "").strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
    if not s:
        return None
    x = float(s)
    if not math.isfinite(x) or x <= 0:
        raise ValueError("cost must be a positive finite number")
    return x


def _issue(line, offer, sku, code, detail=""):
    return {"line": line, "offer_id": offer, "sku": sku, "code": code, "detail": detail}


def parse_cost_csv(text):
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=";")
    header = next(reader, None)
    if not header:
        raise CostCsvError("empty file")
    idx = {h.strip().lower(): i for i, h in enumerate(header)}
    missing = [c for c in REQUIRED if c not in idx]
    if missing:
        raise CostCsvError("missing columns: " + ", ".join(missing))

    def get(row, name):
        i = idx.get(name)
        return row[i] if i is not None and i < len(row) else ""

    records, issues, blocked = {}, [], set()
    rows = 0

    def put(line, offer, sku, day, cost, kind):
        key = (sku, day)
        if key in blocked:
            return
        if key in records:
            if abs(records[key]["cost_price"] - cost) > 0.005:
                del records[key]
                blocked.add(key)
                issues.append(_issue(line, offer, sku, "CONFLICT", day))
            else:
                issues.append(_issue(line, offer, sku, "DUPLICATE_SAME", day))
            return
        records[key] = {"sku": sku, "date_from": day, "cost_price": cost, "kind": kind, "line": line}

    for line, row in enumerate(reader, start=2):
        if not any(x.strip() for x in row):
            continue
        rows += 1
        offer = get(row, "offer_id").strip()
        raw_sku = get(row, "sku").strip()
        if not raw_sku:
            issues.append(_issue(line, offer, None, "NO_SKU"))
            continue
        if not re.fullmatch(r"\d+", raw_sku):
            issues.append(_issue(line, offer, raw_sku, "INVALID_SKU"))
            continue
        sku = int(raw_sku)
        base_day = None
        try:
            base_cost = parse_money(get(row, "cost_price"))
        except ValueError as exc:
            issues.append(_issue(line, offer, sku, "INVALID_COST", str(exc)))
            base_cost = None
        else:
            if base_cost is None:
                issues.append(_issue(line, offer, sku, "NO_COST"))
        try:
            parsed = parse_date(get(row, "date_from"))
        except ValueError:
            issues.append(_issue(line, offer, sku, "INVALID_DATE", get(row, "date_from")))
            base_cost = None
            parsed = None
        else:
            if parsed is None and base_cost is not None:
                issues.append(_issue(line, offer, sku, "DEFAULTED_DATE", DEFAULT_DATE))
        if base_cost is not None:
            base_day = parsed or DEFAULT_DATE
            put(line, offer, sku, base_day, base_cost, "base")
        new_raw, new_date_raw = get(row, "cost_price_new").strip(), get(row, "date_from_new").strip()
        if new_raw or new_date_raw:
            try:
                new_cost = parse_money(new_raw)
                new_day = parse_date(new_date_raw)
            except ValueError as exc:
                issues.append(_issue(line, offer, sku, "INVALID_NEW_PRICE", str(exc)))
                continue
            if new_cost is None or new_day is None:
                issues.append(_issue(line, offer, sku, "INCOMPLETE_NEW_PRICE"))
            elif base_day is not None and new_day <= base_day:
                issues.append(_issue(line, offer, sku, "NEW_DATE_NOT_AFTER_BASE", new_day))
            else:
                put(line, offer, sku, new_day, new_cost, "new")
    return {"records": sorted(records.values(), key=lambda r: (r["sku"], r["date_from"])),
            "issues": issues, "rows": rows}


def plan_changes(cur, records):
    cur.execute("SELECT sku, date_from, cost_price FROM product_cost_history")
    existing, non_iso = {}, 0
    for sku, day, cost in cur.fetchall():
        existing[(int(sku), day)] = float(cost)
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day)):
            non_iso += 1
    inserts, updates, same = [], [], 0
    for r in records:
        key = (r["sku"], r["date_from"])
        if key not in existing:
            inserts.append(r)
        elif abs(existing[key] - r["cost_price"]) > 0.005:
            updates.append(dict(r, old_cost=existing[key]))
        else:
            same += 1
    return {"inserts": inserts, "updates": updates, "same": same, "existing_non_iso_rows": non_iso}


def apply_changes(con, plan, now):
    cur = con.cursor()
    for r in plan["updates"]:
        cur.execute("UPDATE product_cost_history SET cost_price=?, source='csv', created_at=? WHERE sku=? AND date_from=?",
                    (r["cost_price"], now, r["sku"], r["date_from"]))
    for r in plan["inserts"]:
        cur.execute("INSERT INTO product_cost_history (sku, date_from, cost_price, source, created_at) VALUES (?, ?, ?, 'csv', ?)",
                    (r["sku"], r["date_from"], r["cost_price"], now))
