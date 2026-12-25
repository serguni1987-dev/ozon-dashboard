from unitka.unit_econ_compare import compare_rows
from unitka.unit_econ_panel import plan_calc

PLAN = {"units": 10, "price": 1000, "cost": 400, "commission_pct": 40, "other_pct": 2, "tax_pct": 1,
        "fixed_per_unit": 100, "ads": 500, "other_overhead": 500, "target_margin": 10}
ECO = {"totals": {"units": 20, "income": 30000, "cogs": 9000, "commission_pct": 45, "svc_pct_pct": 3,
                  "fixed_per_unit": 120, "overhead": 3000, "gross_profit": 1500, "margin_pct": 5.0}}


def test_compare_rows():
    rows = {r["Показатель"]: r for r in compare_rows(PLAN, plan_calc(PLAN), ECO, 2.0)}
    assert rows["Продажи, шт./мес"]["Факт - план"] == 0.0
    assert rows["Средняя цена, ₽"]["Факт"] == 1500 and rows["Средняя цена, ₽"]["Факт - план"] == 500
    assert rows["Прибыль до налога, ₽/мес"]["План"] == -200
    assert rows["Прибыль до налога, ₽/мес"]["Факт"] == 750
    assert rows["Маржа до налога, %"]["План"] == -2.0
    assert rows["Общие расходы, ₽/мес"]["Факт"] == 1500
