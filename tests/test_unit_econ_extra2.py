from unitka.unit_econ_extra import frozen_rows, price_gap_rows


def test_prices_by_offer_id():
    eco = {"skus": {777: {"offer_id": "A", "units": 4, "income": 8000, "profit": 0}}}
    rows = price_gap_rows(eco, {"A": {"price": 4000, "marketing": 0, "old": 0}}, 3)
    assert rows and rows[0]["Реальная к цене Ozon, %"] == -50.0


def test_frozen_price_by_offer_id():
    catalog = {"B": {"sku": 5, "cost": 50, "stock": 3}}
    rows = frozen_rows(catalog, {"skus": {}}, {"B": {"price": 900, "marketing": 0, "old": 0}})
    assert rows[0]["Цена в Ozon, ₽"] == 900
