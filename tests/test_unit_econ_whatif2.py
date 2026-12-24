from unitka.unit_econ_whatif import breakeven, grid

PLAN = {"units": 10, "price": 1000, "cost": 400, "commission_pct": 40, "other_pct": 2, "tax_pct": 1,
        "fixed_per_unit": 100, "ads": 500, "other_overhead": 500, "target_margin": 10}


def test_breakeven():
    be = breakeven(PLAN)
    assert round(be["units_zero"], 2) == 14.29
    assert be["units_target"] is None


def test_demand_drop():
    profit, _ = grid(PLAN, demand_drop_pct=10)
    rows = {r["Цена"]: r for r in profit}
    assert rows["+10 %"]["Продажи 0 %"] == 143
    assert rows["0 %"]["Продажи 0 %"] == -300


def test_ads_per_extra_unit():
    profit, _ = grid(PLAN, ads_per_extra_unit=10)
    rows = {r["Цена"]: r for r in profit}
    assert rows["0 %"]["Продажи +100 %"] == 300
