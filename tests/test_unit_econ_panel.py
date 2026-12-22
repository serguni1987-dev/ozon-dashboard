from datetime import date

from unitka import unit_econ_panel as u

BASE = {"units": 100, "price": 1000, "cost": 300, "commission_pct": 50, "other_pct": 0, "tax_pct": 0,
        "fixed_per_unit": 100, "ads": 5000, "other_overhead": 0, "target_margin": 10}


def test_plan_calc():
    r = u.plan_calc(BASE)
    assert r["revenue"] == 100000 and r["profit"] == 5000
    assert round(r["margin_pct"], 6) == 5.0
    assert round(r["ads_pct"], 6) == 5.0
    assert round(r["break_even_units"], 6) == 50.0


def test_price_for_target_gives_target_margin():
    price = u.price_for_target(BASE)
    assert round(price, 6) == 1125.0
    assert round(u.plan_calc({**BASE, "price": price})["margin_pct"], 6) == 10.0


def test_price_unreachable():
    assert u.price_for_target({**BASE, "commission_pct": 95}) is None


def test_defaults_from_fact():
    eco = {"totals": {"units": 120.0, "income": 1200000.0, "cogs": 360000.0, "commission_pct": 44.7,
                      "svc_pct_pct": 2.4, "fixed_per_unit": 529.0, "overhead": 180000.0}}
    d = u.defaults_from_fact(eco, 6)
    assert d["units"] == 20.0 and d["price"] == 10000.0 and d["cost"] == 3000.0
    assert d["other_overhead"] == 30000.0 and d["ads"] == 0.0
    assert u.defaults_from_fact({"totals": {"units": 0}}, 6) == {}


def test_period_presets():
    p = u.period_presets(date(2026, 12, 20))
    assert p["Текущий месяц"] == (date(2026, 12, 1), date(2026, 12, 20))
    assert p["Прошлый месяц"] == (date(2026, 11, 1), date(2026, 11, 30))
    assert p["Последние 30 дней"] == (date(2026, 11, 21), date(2026, 12, 20))
    assert p["Свой период"] is None


def test_fact_rows_sorted_and_filtered():
    base = {"units": 0.0, "income": 0.0, "commission": 0.0, "svc_fixed": 0.0, "svc_pct": 0.0,
            "overhead": 0.0, "cogs": 0.0, "profit": 0.0, "margin_pct": 0.0}
    eco = {"skus": {1: {**base, "offer_id": "A", "units": 2.0, "income": 100.0, "profit": 10.0},
                    2: {**base, "offer_id": "B", "units": 1.0, "income": 50.0, "profit": -5.0},
                    3: {**base, "offer_id": "C"}}}
    assert [r["Артикул"] for r in u.fact_rows(eco)] == ["B", "A"]
    assert len(u.fact_rows(eco, only_active=False)) == 3
