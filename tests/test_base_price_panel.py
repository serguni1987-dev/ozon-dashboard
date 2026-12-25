from unitka import base_price_panel as bp


def test_build_items_keeps_only_offers_with_calculation():
    eco = {"skus": {1: {"offer_id": "A", "cost_unit": 100.0}, 2: {"offer_id": "", "cost_unit": 5.0},
                    3: {"offer_id": "C", "cost_unit": 7.0}}}
    floors = {1: {"fixed_unit": 20.0, "rates_pct": 30.0, "commission_pct": 20.0, "price": 200.0,
                  "status": "ok", "min_direct": 150.0}, 2: {"price": 1.0}}
    items = bp.build_items(eco, floors)
    assert list(items) == ["A"]
    assert items["A"]["rec"]["price"] == 200.0 and items["A"]["eco"]["cost_unit"] == 100.0


def test_find_offers_is_case_insensitive_and_exact_first():
    offers = {"AB1": 1, "ab": 2, "XAB": 3, "Z": 4}
    assert bp.find_offers(offers, " ab ") == ["ab", "AB1", "XAB"]
    assert bp.find_offers(offers, "") == []
    assert bp.find_offers(offers, "q") == []