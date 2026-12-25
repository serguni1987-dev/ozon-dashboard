from unitka.unit_econ_scenarios import compare_rows, load_scenarios, save_scenarios, scenarios_path


def fake_calc(plan):
    return {"revenue": plan["units"] * plan["price"], "profit": plan["units"] * 10 - 100,
            "margin_pct": 5.55, "break_even_units": plan["units"] * 2 if plan["units"] else None}


def test_roundtrip(tmp_path):
    path = scenarios_path(tmp_path / "unit_plan.json")
    assert path.name == "unit_plan_scenarios.json"
    assert load_scenarios(path) == {}
    save_scenarios(path, {"База": {"units": 10, "price": 1000}})
    assert load_scenarios(path) == {"База": {"units": 10, "price": 1000}}


def test_broken_file(tmp_path):
    path = tmp_path / "unit_plan_scenarios.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert load_scenarios(path) == {}
    path.write_text("{oops", encoding="utf-8")
    assert load_scenarios(path) == {}


def test_compare_rows():
    rows = compare_rows({"А": {"units": 10, "price": 1000}, "Б": {"units": 0, "price": 500}}, fake_calc)
    assert rows[0]["Прибыль, ₽/мес"] == 0
    assert rows[0]["Безубыточность, шт."] == 20
    assert rows[0]["Маржа, %"] == 5.5 or rows[0]["Маржа, %"] == 5.6
    assert rows[1]["Безубыточность, шт."] is None
