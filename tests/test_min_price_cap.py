from unitka import min_price_writer as w


def test_capped_task_allows_min_equal_to_price():
    plan = [{"offer_id": "A", "min_price": 100.0, "capped": True},
            {"offer_id": "B", "min_price": 100.0}]
    cards = {"A": {"price": 100.0, "old_price": 150.0, "min_price": 0.0},
             "B": {"price": 100.0, "old_price": 150.0, "min_price": 0.0}}
    items, skipped = w.build_apply_items(plan, cards, ["A", "B"])
    assert [i["offer_id"] for i in items] == ["A"] and items[0]["min_price"] == "100"
    assert skipped == [("B", "min_price is not below price")]
def test_cap_plan_keeps_safe_existing_limit_and_caps_the_rest():
    floors = {1: {"min_direct": 100.0}, 2: {"min_direct": 100.0}, 3: {"min_direct": 100.0}, 4: {}}
    mapping = {1: "A", 2: "B", 3: "C", 4: "D"}
    cards = {"A": {"price": 120.0, "old_price": 0.0, "min_price": 105.0},
             "B": {"price": 120.0, "old_price": 0.0, "min_price": 90.0},
             "C": {"price": 120.0, "old_price": 0.0, "min_price": 150.0},
             "D": {"price": 120.0, "old_price": 0.0, "min_price": 0.0}}
    got = {t["offer_id"]: t["min_price"] for t in w.cap_plan([], cards, floors, mapping)}
    assert got == {"A": 105.0, "B": 120.0, "C": 120.0, "D": 120.0}