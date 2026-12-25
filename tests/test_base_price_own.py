from unitka import base_price_apply as bpa

COSTS = {"A": {"cost": 1000.0, "sku": 1, "since": "2026-01-01"}}
LIVE = {"price": 3000.0, "old_price": 4500.0, "min_price": 0.0, "commission": 30.0,
        "logistics": 200.0, "logistics_min": 100.0, "index": ""}
PARAMS = {"margin": 10.0, "floor_margin": 5.0, "other_pct": 5.0, "overhead_pct": 10.0, "tax_pct": 1.0, "ship": 365.0}


def test_plan_without_own():
    row = bpa.plan_item("A", LIVE, COSTS, PARAMS)
    assert row["new_price"] == 2667.0 and row["new_limit"] == 2400.0
    assert row["basis"] == "план"


def test_own_logistics_and_percent_used():
    own = {"A": {"logistics": 500.0, "other_pct": 2.0, "units": 5.0, "basis": "факт"}}
    row = bpa.plan_item("A", LIVE, COSTS, PARAMS, own=own)
    assert row["new_price"] == 3192.0 and row["new_limit"] == 2885.0
    assert row["basis"] == "факт"


def test_own_ignored_for_other_offer():
    own = {"B": {"logistics": 500.0, "other_pct": 2.0, "units": 5.0, "basis": "факт"}}
    assert bpa.plan_item("A", LIVE, COSTS, PARAMS, own=own)["new_price"] == 2667.0


def test_build_plan_passes_own():
    own = {"A": {"logistics": 500.0, "other_pct": 2.0, "units": 5.0, "basis": "факт"}}
    rows = bpa.build_plan({"A": LIVE}, COSTS, PARAMS, own=own)
    assert rows[0]["new_price"] == 3192.0
