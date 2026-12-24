from unitka import rules


def sku(**kw):
    data = {"sku": "1", "offer_id": "A", "stock": 2, "price": 900.0, "min_price": 800.0, "min_price_full": 1000.0}
    data.update(kw)
    return data


def test_between_direct_and_full():
    task = rules.check_price_below_full(sku())
    assert task.rule_id == "price_below_full" and task.money_impact == 200.0


def test_below_direct_belongs_to_other_rule():
    assert rules.check_price_below_full(sku(price=700.0)) is None


def test_price_covers_full():
    assert rules.check_price_below_full(sku(price=1000.0)) is None


def test_no_stock_or_no_data():
    assert rules.check_price_below_full(sku(stock=0)) is None
    assert rules.check_price_below_full(sku(min_price_full=None)) is None


def test_rule_registered():
    assert rules.check_price_below_full in rules.ALL_RULES
