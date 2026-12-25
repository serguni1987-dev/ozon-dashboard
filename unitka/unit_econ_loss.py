"""Пульт: убыточные SKU и цена выхода в 0 % и в целевую маржу. Только расчёт."""
from __future__ import annotations


def _f(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def exit_price(s, target):
    """Цена SKU, при которой маржа = target %: свои проценты SKU к выручке остаются прежними."""
    units, income = _f(s.get("units")), _f(s.get("income"))
    if units <= 0 or income <= 0:
        return None
    rates = (_f(s.get("commission")) + _f(s.get("svc_pct")) + _f(s.get("overhead"))) / income * 100.0 + target
    denom = 1 - rates / 100.0
    if denom < 0.10:
        return None
    return (_f(s.get("cogs")) + _f(s.get("svc_fixed"))) / units / denom


def loss_rows(eco, target=10.0, min_units=3):
    rows = []
    for sku, s in eco["skus"].items():
        units, income, profit = _f(s.get("units")), _f(s.get("income")), _f(s.get("profit"))
        if units <= 0 or income <= 0 or profit >= 0:
            continue
        price = income / units
        zero, goal = exit_price(s, 0.0), exit_price(s, target)
        rows.append({
            "Артикул": s.get("offer_id") or str(sku),
            "SKU": sku,
            "Штук": round(units, 1),
            "Цена сейчас, ₽": round(price),
            "Прибыль, ₽": round(profit),
            "Маржа, %": round(profit / income * 100.0, 1),
            "Цена для 0 %, ₽": round(zero) if zero else None,
            "Рост до 0 %, %": round((zero / price - 1) * 100.0, 1) if zero else None,
            f"Цена для {target:g} %, ₽": round(goal) if goal else None,
            f"Рост до {target:g} %, %": round((goal / price - 1) * 100.0, 1) if goal else None,
            "Мало продаж": "да" if units < min_units else "",
        })
    rows.sort(key=lambda r: r["Прибыль, ₽"])
    return rows


def loss_summary(rows):
    reliable = [r for r in rows if not r["Мало продаж"]]
    return {"count": len(rows), "total_loss": -sum(r["Прибыль, ₽"] for r in rows),
            "reliable_count": len(reliable), "reliable_loss": -sum(r["Прибыль, ₽"] for r in reliable)}
