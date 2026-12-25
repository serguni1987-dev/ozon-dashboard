"""Пульт: фактическая юнит-экономика по месяцам. Только расчёт."""
from __future__ import annotations

from datetime import date, timedelta


def _f(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def month_ranges(year, today):
    """[(подпись, первый день, последний день включительно)] с января до текущего месяца."""
    out = []
    last_month = today.month if today.year == year else 12
    for month in range(1, last_month + 1):
        first = date(year, month, 1)
        nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        end = min(nxt - timedelta(days=1), today)
        out.append((f"{year}-{month:02d}", first, end))
    return out


def monthly_rows(loader, ranges):
    """loader(date_from_iso, date_to_iso_включительно) -> результат sku_economics."""
    rows = []
    for label, first, last in ranges:
        t = loader(first.isoformat(), last.isoformat())["totals"]
        rows.append({
            "Месяц": label,
            "Выручка": round(_f(t.get("income"))),
            "Штук": round(_f(t.get("units")), 1),
            "Прибыль": round(_f(t.get("gross_profit"))),
            "Маржа, %": round(_f(t.get("margin_pct")), 1),
            "Комиссия, %": round(_f(t.get("commission_pct")), 1),
            "Общие расходы, %": round(_f(t.get("overhead_pct")), 1),
            "Фикс на шт., ₽": round(_f(t.get("fixed_per_unit"))),
        })
    return rows
