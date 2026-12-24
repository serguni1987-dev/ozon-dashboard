from unitka.fact_report import build_rows


def test_rows_sorted_by_gap():
    eco = {"skus": {
        "1": {"offer_id": "A", "units": 5, "income": 1000, "profit": 50, "direct_profit": 120,
              "commission": 200, "svc_fixed": 100, "svc_pct": 20, "cost_unit": 100},
        "2": {"offer_id": "B", "units": 2, "income": 500, "profit": 100, "direct_profit": 150},
        "3": {"offer_id": "C", "units": 0, "income": 0},
    }}
    rows = build_rows(eco, 10.0)
    assert [r["offer_id"] for r in rows] == ["A", "B"]
    assert rows[0]["margin_pct"] == 5.0
    assert rows[0]["gap_pct"] == -5.0
    assert rows[0]["logistics_per_unit"] == 20.0
    assert rows[1]["gap_pct"] == 10.0
