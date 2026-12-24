"""Пульт: сравнение плановой и фактической юнит-экономики. Только расчёт."""
from __future__ import annotations


def _f(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def compare_rows(plan, plan_res, eco, months):
    """plan - вводные плана, plan_res - plan_calc(plan), eco - sku_economics, months - длина периода в месяцах."""
    t = eco["totals"]
    months = months if months > 0 else 1.0
    units, income = _f(t.get("units")), _f(t.get("income"))
    revenue = _f(plan_res.get("revenue"))
    plan_before_tax = _f(plan_res.get("profit")) + _f(plan_res.get("tax"))
    lines = [
        ("Продажи, шт./мес", _f(plan.get("units")), units / months, 1),
        ("Средняя цена, ₽", _f(plan.get("price")), income / units if units > 0 else 0.0, 0),
        ("Себестоимость на шт., ₽", _f(plan.get("cost")), _f(t.get("cogs")) / units if units > 0 else 0.0, 0),
        ("Комиссия, % выручки", _f(plan.get("commission_pct")), _f(t.get("commission_pct")), 1),
        ("Эквайринг и прочие услуги, %", _f(plan.get("other_pct")), _f(t.get("svc_pct_pct")), 1),
        ("Логистика и возвраты на шт., ₽", _f(plan.get("fixed_per_unit")), _f(t.get("fixed_per_unit")), 0),
        ("Общие расходы, ₽/мес", _f(plan.get("ads")) + _f(plan.get("other_overhead")), _f(t.get("overhead")) / months, 0),
        ("Выручка, ₽/мес", revenue, income / months, 0),
        ("Прибыль до налога, ₽/мес", plan_before_tax, _f(t.get("gross_profit")) / months, 0),
        ("Маржа до налога, %", plan_before_tax / revenue * 100.0 if revenue > 0 else 0.0, _f(t.get("margin_pct")), 1),
    ]
    return [{"Показатель": name, "План": round(p, nd), "Факт": round(f, nd), "Факт - план": round(f - p, nd)}
            for name, p, f, nd in lines]
