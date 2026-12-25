from unitka import price_card as pc


def test_price_for_margin_and_back():
    price = pc.price_for_margin(100.0, 20.0, 30.0, 10.0, 10.0)
    assert price == 240.0
    profit, margin = pc.profit_at(price, 100.0, 20.0, 30.0, 10.0)
    assert round(profit, 2) == 24.0 and round(margin, 2) == 10.0


def test_price_for_margin_unreachable_or_no_cost():
    assert pc.price_for_margin(0.0, 20.0, 30.0, 10.0, 10.0) is None
    assert pc.price_for_margin(100.0, 20.0, 60.0, 30.0, 20.0) is None


def test_step_limited_both_directions():
    assert pc.step_limited(200.0, 240.0) == 230.0
    assert pc.step_limited(300.0, 240.0) == 255.0
    assert pc.step_limited(200.0, 210.0) == 210.0


def test_base_margin_reads_label_and_rejects_bad_values():
    assert pc.base_margin(grid=[["Маржа базовой цены, %", 12]]) == 12.0
    assert pc.base_margin(grid=[["Маржа базовой цены, %", "15%"]]) == 15.0
    assert pc.base_margin(grid=[["Маржа базовой цены, %", 95]]) is None
    assert pc.base_margin(grid=[["Другое", 5]]) is None
    assert pc.base_margin() is None


def test_sku_card_profit_and_target():
    eco = {"offer_id": "A", "cost_unit": 100.0}
    rec = {"fixed_unit": 20.0, "rates_pct": 30.0, "commission_pct": 20.0}
    card = pc.sku_card(eco, rec, 10.0, 200.0, 10.0)
    assert card["target_price"] == 240.0 and card["next_price"] == 230.0
    assert round(card["profit_unit"], 2) == 0.0 and round(card["margin_now"], 2) == 0.0