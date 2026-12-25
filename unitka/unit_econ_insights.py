"""Пульт: подсказки к фактической юнит-экономике. Только расчёт, без записи."""
from __future__ import annotations

from statistics import median

MIN_UNITS = 3
PARTS = ("Комиссия", "Услуги Ozon", "Себестоимость", "Общие расходы")


def _f(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _shares(s, income):
    return {
        "Комиссия": _f(s.get("commission")) / income * 100.0,
        "Услуги Ozon": (_f(s.get("svc_fixed")) + _f(s.get("svc_pct"))) / income * 100.0,
        "Себестоимость": _f(s.get("cogs")) / income * 100.0,
        "Общие расходы": _f(s.get("overhead")) / income * 100.0,
    }


def driver_rows(eco, min_units=MIN_UNITS):
    """По SKU: доли расходов в выручке и статья, которая сильнее всего выше типичной (медиана по SKU)."""
    items = []
    for sku, s in (eco.get("skus") or {}).items():
        units, income = _f(s.get("units")), _f(s.get("income"))
        if units > 0 and income > 0:
            items.append((sku, s, units, income, _shares(s, income)))
    base = [i for i in items if i[2] >= min_units] or items
    med = {p: median(i[4][p] for i in base) for p in PARTS} if base else {}
    rows = []
    for sku, s, units, income, shares in items:
        gaps = {p: shares[p] - med[p] for p in PARTS}
        main = max(gaps, key=gaps.get)
        rows.append({
            "Артикул": s.get("offer_id") or str(sku),
            "Штук": round(units, 1),
            "Выручка": round(income),
            "Прибыль": round(_f(s.get("profit"))),
            "Маржа, %": round(_f(s.get("profit")) / income * 100.0, 1),
            "Комиссия, %": round(shares["Комиссия"], 1),
            "Услуги Ozon, %": round(shares["Услуги Ozon"], 1),
            "Себестоимость, %": round(shares["Себестоимость"], 1),
            "Общие расходы, %": round(shares["Общие расходы"], 1),
            "Выше типичного": main if gaps[main] > 0 else "-",
            "Превышение, п.п.": round(max(gaps[main], 0.0), 1),
            "Мало данных": units < min_units,
        })
    rows.sort(key=lambda r: r["Прибыль"])
    return rows


def data_warnings(eco):
    missing = [s.get("offer_id") or str(k) for k, s in (eco.get("skus") or {}).items()
               if s.get("cost_missing") and _f(s.get("units")) > 0]
    out = []
    if missing:
        tail = ", ".join(missing[:5]) + ("..." if len(missing) > 5 else "")
        out.append(f"Нет себестоимости у {len(missing)} SKU с продажами, прибыль по ним завышена: {tail}")
    return out
