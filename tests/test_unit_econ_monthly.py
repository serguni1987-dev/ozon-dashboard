from datetime import date

from unitka.unit_econ_monthly import month_ranges, monthly_rows


def test_month_ranges():
    r = month_ranges(2026, date(2026, 12, 24))
    assert len(r) == 12
    assert r[0][1:] == (date(2026, 1, 1), date(2026, 1, 31))
    assert r[1][2] == date(2026, 2, 28)
    assert r[-1][1:] == (date(2026, 12, 1), date(2026, 12, 24))
    assert len(month_ranges(2026, date(2026, 3, 5))) == 3


def test_monthly_rows():
    calls = []
    def loader(a, b):
        calls.append((a, b))
        return {"totals": {"income": 1000.0, "units": 4, "gross_profit": 100.0, "margin_pct": 10.0,
                           "commission_pct": 45.0, "overhead_pct": 15.0, "fixed_per_unit": 529.0}}
    rows = monthly_rows(loader, month_ranges(2026, date(2026, 2, 10)))
    assert calls == [("2026-01-01", "2026-01-31"), ("2026-02-01", "2026-02-10")]
    assert rows[0]["Маржа, %"] == 10.0 and rows[1]["Месяц"] == "2026-02"
