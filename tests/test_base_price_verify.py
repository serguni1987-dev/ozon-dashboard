from unitka.base_price_verify import compare


def _item(offer, price, old, floor):
    return {"offer_id": offer, "price": str(price), "old_price": str(old), "min_price": str(floor)}


def test_compare_detects_differences():
    payload = [_item("A", 100, 150, 90), _item("B", 200, 300, 180), _item("C", 50, 80, 40)]
    cards = {"A": {"price": 100.0, "old_price": 150.0, "min_price": 90.0},
             "B": {"price": 210.0, "old_price": 300.0, "min_price": 180.0}}
    bad = dict(compare(payload, cards))
    assert "A" not in bad
    assert "B" in bad
    assert bad["C"] == "нет в Ozon"
