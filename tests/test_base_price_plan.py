from unitka import base_price_plan as bp

ECO = {"offer_id": "A", "cost_unit": 100.0}
REC = {"fixed_unit": 20.0, "rates_pct": 30.0, "commission_pct": 20.0}


def row(price, comm=20.0, min_price=0.0, eco=ECO):
    live = {"price": price, "commission": comm, "min_price": min_price}
    return bp.plan_row("A", eco, REC, 10.0, live, 10.0)


def test_raise_within_step_reaches_target_margin():
    r = row(220.0, min_price=250.0)
    assert r["action"] == bp.RAISE and r["new_price"] == 240.0 and r["margin_new"] == 10.0
    assert r["note"]


def test_far_from_target_goes_to_manager():
    r = row(100.0)
    assert r["action"] == bp.MANUAL and r["new_price"] is None and "+140%" in r["note"]


def test_keep_when_at_target_and_lower_when_above():
    assert row(240.0)["action"] == bp.KEEP
    r = row(300.0)
    assert r["action"] == bp.LOWER and r["new_price"] == 255.0


def test_live_commission_replaces_store_commission():
    r = row(280.0, comm=30.0)
    assert r["action"] == bp.RAISE and r["new_price"] == 300.0


def test_skips_without_cost_price_or_commission():
    assert row(220.0, eco={"offer_id": "A", "cost_unit": 0.0})["action"] == bp.SKIP
    assert row(0.0)["action"] == bp.SKIP
    assert row(220.0, comm=None)["action"] == bp.SKIP


def test_live_values_parses_ozon_items():
    items = [{"offer_id": "A", "price": {"price": "250", "old_price": "400", "min_price": "200"},
              "commissions": {"sales_percent_fbo": 40, "sales_percent_fbs": 35}}, {"price": {}}]
    assert bp.live_values(items) == {"A": {"price": 250.0, "old_price": 400.0, "min_price": 200.0, "commission": 40.0, "index": ""}}
def test_manual_gap_is_adjustable():
    live = {"price": 100.0, "commission": 20.0, "min_price": 0.0}
    assert bp.plan_row("A", ECO, REC, 10.0, live, 10.0)["action"] == bp.MANUAL
    r = bp.plan_row("A", ECO, REC, 10.0, live, 10.0, manual_gap=2.0)
    assert r["action"] == bp.RAISE and r["new_price"] == 115.0
def test_break_even_price_is_zero_margin_price():
    assert row(220.0)["break_even"] == 200.0