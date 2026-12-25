from unitka.unit_econ_insights import data_warnings, driver_rows


def _sku(offer, units, commission, cogs, profit, missing=False):
    return {"offer_id": offer, "units": units, "income": 1000.0, "commission": commission,
            "svc_fixed": 50.0, "svc_pct": 0.0, "cogs": cogs, "overhead": 50.0, "profit": profit,
            "cost_missing": missing}


def test_main_driver_is_commission():
    eco = {"skus": {"1": _sku("A", 5, 300, 400, 200), "2": _sku("B", 5, 300, 400, 200),
                    "3": _sku("C", 5, 600, 400, -100), "4": _sku("D", 1, 300, 400, 200)}}
    rows = {r["Артикул"]: r for r in driver_rows(eco, min_units=3)}
    assert rows["C"]["Выше типичного"] == "Комиссия"
    assert rows["C"]["Превышение, п.п."] == 30.0
    assert rows["D"]["Мало данных"] is True
    assert rows["A"]["Мало данных"] is False
    assert [r["Артикул"] for r in driver_rows(eco)][0] == "C"


def test_data_warnings():
    eco = {"skus": {"1": _sku("A", 5, 300, 400, 200, missing=True), "2": _sku("B", 0, 0, 0, 0, missing=True)}}
    texts = data_warnings(eco)
    assert len(texts) == 1 and "A" in texts[0] and "1 SKU" in texts[0]
    assert data_warnings({"skus": {}}) == []
