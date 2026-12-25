from unitka import actions_apply, actions_panel

DATA = {"overhead": 0.0, "items": {
    "X1": {"rec": {"fixed_unit": 600.0, "rates_pct": 55.0, "commission_pct": 52.0}},
    "X2": {"rec": {"fixed_unit": 700.0, "rates_pct": 56.0, "commission_pct": 52.0}}}}


def test_fallback_uses_medians_and_cost():
    econ = {"X1": {"cost": 100.0, "fixed": 600.0, "rates": 55.0}}
    result = actions_panel.add_fallback(econ, DATA, ["X1", "NEW", "NOCOST"],
                                        lookup=lambda o: {"NEW": (2000.0, 52.0)}.get(o))
    assert result["X1"] == econ["X1"]
    assert result["NEW"] == {"cost": 2000.0, "fixed": 650.0, "rates": 55.5, "estimate": True}
    assert "NOCOST" not in result


def test_estimate_flag_in_rows():
    action = {"id": 1, "title": "T", "action_type": "X"}
    product = {"id": 10, "price": 9025, "action_price": 9025, "min_seller_price": 7615}
    econ = {"A": {"cost": 2118.0, "fixed": 650.0, "rates": 55.5, "estimate": True}}
    row = actions_apply.build_rows([(action, product)], {10: "A"}, econ)[0]
    assert row["estimate"] is True and row["verdict"] == "ok"
