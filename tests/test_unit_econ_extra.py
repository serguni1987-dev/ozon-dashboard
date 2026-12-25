import pytest

from unitka.unit_econ_extra import frozen_rows, pareto, price_gap_rows, tax_estimate


def test_tax():
    assert tax_estimate(100000, 1000000, 15, 1) == 15000
    assert tax_estimate(-5000, 1000000, 15, 1) == 10000
    assert tax_estimate(0, 0, 15, 1) == 0


def test_price_gap():
    eco = {"skus": {1: {"offer_id": "A", "units": 4, "income": 8000, "profit": -100},
                    2: {"offer_id": "B", "units": 1, "income": 500, "profit": 5}}}
    prices = {1: {"price": 4000, "marketing": 3500, "old": 9000}, 2: {"price": 500, "marketing": 0, "old": 0}}
    rows = price_gap_rows(eco, prices, 3)
    assert len(rows) == 1
    assert rows[0]["Реальная цена продажи, ₽"] == 2000
    assert rows[0]["Реальная к цене Ozon, %"] == -50.0


def test_frozen():
    catalog = {"A": {"sku": 1, "cost": 100, "stock": 5}, "B": {"sku": 2, "cost": 50, "stock": 3},
               "C": {"sku": 3, "cost": 0, "stock": 9}, "D": {"sku": 4, "cost": 10, "stock": 2}}
    eco = {"skus": {1: {"units": 2}, 2: {"units": 0}}}
    rows = frozen_rows(catalog, eco)
    assert [r["Артикул"] for r in rows] == ["B", "D"]
    assert rows[0]["Заморожено, ₽"] == 150


def test_pareto():
    eco = {"skus": {1: {"offer_id": "A", "income": 8000, "profit": 100},
                    2: {"offer_id": "B", "income": 1500, "profit": -50},
                    3: {"offer_id": "C", "income": 500, "profit": 10}}}
    rows, sm = pareto(eco)
    assert [r["Накопленная доля, %"] for r in rows] == [80.0, 95.0, 100.0]
    assert sm["n80"] == 1 and sm["n_active"] == 3
    assert sm["profit_pos_count"] == 2 and sm["profit_pos_sum"] == 110 and sm["loss_sum"] == 50


def test_excel():
    pd = pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from unitka.unit_econ_extra import build_excel
    assert build_excel(pd, {"A": pd.DataFrame({"x": [1]}), "B": pd.DataFrame()})[:2] == b"PK"
