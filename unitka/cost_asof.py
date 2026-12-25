"""Себестоимость на дату: цена с наибольшей date_from не позже этой даты.

Дата раньше первой записи: берётся первая цена (как раньше, когда у SKU одна цена).
Новая закупка с датой не пересчитывает прошлые периоды.
"""
from __future__ import annotations

import calendar
import re
from bisect import bisect_right

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


def key(sku):
    try:
        return int(sku)
    except (TypeError, ValueError):
        return str(sku)


def load_steps(cur):
    """{sku: (даты по возрастанию, цены)} из product_cost_history; битые строки пропускаются."""
    cur.execute("SELECT sku, date_from, cost_price FROM product_cost_history ORDER BY sku, date_from")
    raw = {}
    for sku, day, cost in cur.fetchall():
        day = str(day or "")[:10]
        try:
            price = float(cost)
        except (TypeError, ValueError):
            continue
        if sku is None or not _ISO.fullmatch(day) or not price > 0:
            continue
        raw.setdefault(key(sku), {})[day] = price
    out = {}
    for k, by_day in raw.items():
        days = sorted(by_day)
        out[k] = (days, [by_day[d] for d in days])
    return out


def cost_on(steps, sku, day):
    entry = steps.get(key(sku))
    if not entry:
        return 0.0
    days, prices = entry
    i = bisect_right(days, str(day)[:10]) - 1
    return prices[max(i, 0)]


def month_end(month):
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year:04d}-{mon:02d}-{calendar.monthrange(year, mon)[1]:02d}"