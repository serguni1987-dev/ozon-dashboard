from unitka.today_view import group_by_sku


def task(rule, sku, effect):
    return {"rule_id": rule, "sku": sku, "offer_id": sku, "problem": "", "action": "", "effect": effect}


def order(tasks, passports):
    return [c["sku"] for c in group_by_sku(tasks, passports)]


def test_idle_price_gap_goes_between_out_of_stock_and_dead_stock():
    tasks = [task("dead_stock", "C", 9999), task("price_below_min", "A", 100), task("out_of_stock", "B", 50)]
    passports = {"A": {"sold_14d": 0}, "B": {"sold_14d": 1}, "C": {"sold_14d": 0}}
    assert order(tasks, passports) == ["B", "A", "C"]


def test_price_gap_with_sales_stays_in_top_tier():
    tasks = [task("out_of_stock", "B", 9999), task("price_below_min", "A", 10)]
    passports = {"A": {"sold_14d": 3}, "B": {"sold_14d": 1}}
    assert order(tasks, passports) == ["A", "B"]


def test_unknown_sales_do_not_lower_price_gap():
    tasks = [task("out_of_stock", "B", 9999), task("price_below_min", "A", 10)]
    assert order(tasks, {}) == ["A", "B"]
    assert order(tasks, {"A": {"sold_14d": None}, "B": {}}) == ["A", "B"]


def test_card_order_uses_leading_kind_amount_not_dead_stock_amount():
    tasks = [task("price_below_min", "X", 562), task("dead_stock", "X", 3270),
             task("price_below_min", "Y", 2177)]
    passports = {"X": {"sold_14d": 0}, "Y": {"sold_14d": 0}}
    cards = group_by_sku(tasks, passports)
    assert [c["sku"] for c in cards] == ["Y", "X"]
    x = cards[1]
    assert [t["rule_id"] for t in x["tasks"]] == ["price_below_min", "dead_stock"]
    assert x["top_effect"] == 3270


def test_negative_margin_first():
    tasks = [task("out_of_stock", "B", 9999), task("negative_margin", "N", 1)]
    assert order(tasks, {"N": {"sold_14d": 1}, "B": {"sold_14d": 1}}) == ["N", "B"]
