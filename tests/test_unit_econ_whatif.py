from unitka.unit_econ_whatif import factors, grid

PLAN = {"units": 10, "price": 1000, "cost": 400, "commission_pct": 40, "other_pct": 2, "tax_pct": 1,
        "fixed_per_unit": 100, "ads": 500, "other_overhead": 500, "target_margin": 10}


def test_grid():
    profit, margin = grid(PLAN)
    rows = {r["Цена"]: r for r in profit}
    assert rows["0 %"]["Продажи 0 %"] == -300
    assert rows["+10 %"]["Продажи 0 %"] == 270
    assert {r["Цена"] for r in margin} == {"-10 %", "-5 %", "0 %", "+5 %", "+10 %", "+20 %"}


def test_factors():
    rows = {r["Что меняем"]: r for r in factors(PLAN)}
    assert rows["Комиссия +5 п.п."]["Изменение, ₽/мес"] == -500
    assert rows["Комиссия -5 п.п."]["Изменение, ₽/мес"] == 500
    assert rows["Общие расходы -20 %"]["Изменение, ₽/мес"] == 200
