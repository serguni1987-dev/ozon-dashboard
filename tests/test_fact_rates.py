from datetime import date

from unitka import fact_rates as fr


def eco(**kw):
    base = {"offer_id": "A1", "units": 5.0, "income": 50000.0, "svc_fixed": 2500.0, "svc_pct": 1200.0}
    base.update(kw)
    return {"skus": {1: base}}


def test_fact_for_enough_units():
    r = fr.own_rates(eco())["A1"]
    assert r["logistics"] == 500.0
    assert round(r["other_pct"], 2) == 2.4
    assert r["basis"] == "факт"


def test_plan_for_few_units():
    assert fr.own_rates(eco(units=2.0)) == {}


def test_boundary_three_units():
    assert "A1" in fr.own_rates(eco(units=3.0))


def test_no_income_offer_or_logistics_skipped():
    assert fr.own_rates(eco(income=0.0)) == {}
    assert fr.own_rates(eco(offer_id="")) == {}
    assert fr.own_rates(eco(svc_fixed=0.0)) == {}
    assert fr.own_rates(eco(svc_fixed=-10.0)) == {}


def test_negative_percent_services_clamped():
    assert fr.own_rates(eco(svc_pct=-5.0))["A1"]["other_pct"] == 0.0


def test_period_starts_on_month_start():
    assert fr.period_bounds(90, today=date(2026, 12, 23)) == ("2026-09-01", "2026-12-24")
    assert fr.period_bounds(30, today=date(2026, 1, 5)) == ("2025-12-01", "2026-01-06")
