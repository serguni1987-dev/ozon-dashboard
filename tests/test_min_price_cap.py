from unitka import min_price_writer as w


def test_capped_task_allows_min_equal_to_price():
    plan = [{"offer_id": "A", "min_price": 100.0, "capped": True},
            {"offer_id": "B", "min_price": 100.0}]
    cards = {"A": {"price": 100.0, "old_price": 150.0, "min_price": 0.0},
             "B": {"price": 100.0, "old_price": 150.0, "min_price": 0.0}}
    items, skipped = w.build_apply_items(plan, cards, ["A", "B"])
    assert [i["offer_id"] for i in items] == ["A"] and items[0]["min_price"] == "100"
    assert skipped == [("B", "min_price is not below price")]