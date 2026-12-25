from unitka import actions_panel

DATA = {"items": {"A": {"eco": {"cost_unit": 100.0}, "rec": {"commission_pct": 52.0}}}}
PLAN = {"acq": 1.0, "tax": 1.0, "ads": 5.0, "misc": 2.0, "returns": 2.0}


def test_plan_econ_uses_plan_percents_and_fixed():
    fixed = {"A": 300.0, "B": 310.0, "C": 320.0}
    lookup = lambda o: {"B": (2000.0, 52.0)}.get(o)
    result = actions_panel.plan_econ(DATA, ["A", "B", "C", "D"], PLAN, fixed, lookup=lookup)
    assert result["A"] == {"cost": 100.0, "fixed": 300.0, "rates": 63.0, "estimate": False}
    assert result["B"] == {"cost": 2000.0, "fixed": 310.0, "rates": 63.0, "estimate": False}
    assert "C" not in result and "D" not in result
