from unitka.unit_econ_loss import exit_price, loss_rows, loss_summary

ECO = {"skus": {
    1: {"offer_id": "A", "units": 10, "income": 10000, "commission": 4000, "svc_fixed": 500, "svc_pct": 200,
        "overhead": 1000, "cogs": 5000, "profit": -700},
    2: {"offer_id": "B", "units": 10, "income": 10000, "commission": 3000, "svc_fixed": 0, "svc_pct": 0,
        "overhead": 500, "cogs": 3000, "profit": 3500},
    3: {"offer_id": "C", "units": 2, "income": 2000, "commission": 800, "svc_fixed": 0, "svc_pct": 0,
        "overhead": 200, "cogs": 1500, "profit": -500},
}}


def test_exit_price_gives_target():
    s = ECO["skus"][1]
    price = exit_price(s, 0.0)
    assert round(price) == 1146
    assert round(exit_price(s, 10.0)) == 1447


def test_loss_rows():
    rows = loss_rows(ECO, 10.0, 3)
    assert [r["Артикул"] for r in rows] == ["A", "C"]
    a = rows[0]
    assert a["Цена сейчас, ₽"] == 1000 and a["Цена для 0 %, ₽"] == 1146 and a["Рост до 0 %, %"] == 14.6
    assert a["Цена для 10 %, ₽"] == 1447 and a["Мало продаж"] == ""
    assert rows[1]["Мало продаж"] == "да"


def test_summary():
    sm = loss_summary(loss_rows(ECO, 10.0, 3))
    assert sm == {"count": 2, "total_loss": 1200, "reliable_count": 1, "reliable_loss": 700}


def test_impossible_target():
    assert exit_price({"units": 1, "income": 100, "commission": 95, "cogs": 10}, 0.0) is None
