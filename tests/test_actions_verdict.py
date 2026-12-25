from unitka import actions_apply

ACTION = {"id": 1, "title": "T", "action_type": "X"}
ECON = {"A": {"cost": 300.0, "fixed": 50.0, "rates": 52.0}}


def _row(action_price):
    product = {"id": 10, "price": 1000, "action_price": action_price, "min_seller_price": 500, "add_mode": "MANUAL"}
    return actions_apply.build_rows([(ACTION, product)], {10: "A"}, ECON)[0]


def test_break_even_and_target_prices():
    row = _row(800)
    assert row["break_even"] == 729.0
    assert row["target_price"] == 921.0


def test_verdicts():
    assert _row(700)["verdict"] == "loss"
    assert _row(800)["verdict"] == "thin"
    assert _row(950)["verdict"] == "ok"


def test_no_econ_no_verdict():
    product = {"id": 10, "price": 1000, "action_price": 800, "min_seller_price": 500}
    row = actions_apply.build_rows([(ACTION, product)], {10: "A"}, None)[0]
    assert row["verdict"] == "" and row["break_even"] is None
