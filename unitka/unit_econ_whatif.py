"""Пульт: таблицы «что если» для плановой юнит-экономики. Только расчёт."""
from __future__ import annotations

PRICE_STEPS = (-10, -5, 0, 5, 10, 20)
UNIT_STEPS = (-20, 0, 20, 50, 100)


def _f(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _label(value):
    return "0 %" if value == 0 else f"{value:+d} %"


def grid(plan, price_steps=PRICE_STEPS, unit_steps=UNIT_STEPS, demand_drop_pct=0.0, ads_per_extra_unit=0.0):
    """(прибыль, маржа): строки - изменение цены, столбцы - изменение объёма продаж.

    demand_drop_pct - на сколько % падают продажи при росте цены на 10 % (линейно, при снижении цены растут).
    ads_per_extra_unit - рублей рекламы на каждую штуку сверх текущего объёма.
    """
    from .unit_econ_panel import plan_calc

    base_units = _f(plan.get("units"))
    profit_rows, margin_rows = [], []
    for dp in price_steps:
        price_k = max(0.0, 1.0 - _f(demand_drop_pct) / 100.0 * dp / 10.0)
        prow, mrow = {"Цена": _label(dp)}, {"Цена": _label(dp)}
        for du in unit_steps:
            units = base_units * (1 + du / 100.0) * price_k
            case = dict(plan)
            case["price"] = _f(plan.get("price")) * (1 + dp / 100.0)
            case["units"] = units
            case["ads"] = _f(plan.get("ads")) + _f(ads_per_extra_unit) * max(0.0, units - base_units)
            res = plan_calc(case)
            prow[f"Продажи {_label(du)}"] = round(res["profit"])
            mrow[f"Продажи {_label(du)}"] = round(res["margin_pct"], 1)
        profit_rows.append(prow)
        margin_rows.append(mrow)
    return profit_rows, margin_rows


def breakeven(plan):
    """Сколько штук в месяц нужно при текущей цене: для нуля и для целевой маржи (None - недостижимо)."""
    price = _f(plan.get("price"))
    pct = _f(plan.get("commission_pct")) + _f(plan.get("other_pct")) + _f(plan.get("tax_pct"))
    fixed = _f(plan.get("cost")) + _f(plan.get("fixed_per_unit"))
    overhead = _f(plan.get("ads")) + _f(plan.get("other_overhead"))
    target = _f(plan.get("target_margin", 10))

    def need(extra_pct):
        contrib = price * (1 - (pct + extra_pct) / 100.0) - fixed
        if contrib <= 0:
            return None
        return overhead / contrib

    return {"units_zero": need(0.0), "units_target": need(target), "target": target, "units_now": _f(plan.get("units"))}


def factors(plan):
    """Эффект изменения одного фактора на прибыль плана."""
    from .unit_econ_panel import plan_calc

    def scaled(**mult):
        case = dict(plan)
        for key, k in mult.items():
            case[key] = _f(plan.get(key)) * k
        return case

    def shifted(key, delta):
        case = dict(plan)
        case[key] = _f(plan.get(key)) + delta
        return case

    cases = [
        ("Комиссия +5 п.п.", shifted("commission_pct", 5)),
        ("Комиссия -5 п.п.", shifted("commission_pct", -5)),
        ("Себестоимость +10 %", scaled(cost=1.1)),
        ("Себестоимость -10 %", scaled(cost=0.9)),
        ("Логистика +20 %", scaled(fixed_per_unit=1.2)),
        ("Логистика -20 %", scaled(fixed_per_unit=0.8)),
        ("Общие расходы +20 %", scaled(ads=1.2, other_overhead=1.2)),
        ("Общие расходы -20 %", scaled(ads=0.8, other_overhead=0.8)),
    ]
    base = plan_calc(plan)["profit"]
    rows = []
    for name, case in cases:
        res = plan_calc(case)
        rows.append({"Что меняем": name, "Прибыль, ₽/мес": round(res["profit"]),
                     "Изменение, ₽/мес": round(res["profit"] - base), "Маржа, %": round(res["margin_pct"], 1)})
    return rows
