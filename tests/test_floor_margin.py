import sqlite3

from unitka import settings, unit_core


def _cur():
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute("CREATE TABLE products (sku INTEGER, offer_id TEXT, name TEXT)")
    cur.execute("CREATE TABLE current_prices (offer_id TEXT, price REAL, marketing_price REAL, "
                "sales_percent_fbs REAL, sales_percent_fbo REAL, fetched_at TEXT)")
    cur.execute("INSERT INTO products VALUES (1, 'A', 'n')")
    cur.execute("INSERT INTO current_prices VALUES ('A', 6493, 6493, 52, 52, '2026-12-17')")
    return conn, cur


def _eco():
    sku = {"offer_id": "A", "name": "", "delivered": 10.0, "returned": 0.0, "units": 10.0,
           "income": 10000.0, "commission": 4000.0, "svc_fixed": 1000.0, "svc_pct": 0.0,
           "cost_unit": 2000.0, "cogs": 20000.0, "stock": 1}
    totals = {"overhead_pct": 0.0, "svc_pct_pct": 0.0, "commission_pct": 44.0, "fixed_per_unit": 100.0}
    return {"skus": {1: sku}, "totals": totals}


def test_floor_margin_read_from_sheet_grid():
    grid = [["Целевая маржа, %", 20], ["Маржа нижнего порога, %", 5]]
    out = settings.unit_params(grid=grid)
    assert out["floor_margin_pct"] == 5.0
    assert out["target_margin_pct"] == 20.0


def test_floor_margin_missing_or_invalid_is_none():
    assert settings.unit_params(grid=[["Целевая маржа, %", 20]])["floor_margin_pct"] is None
    assert settings.unit_params(grid=[["Маржа нижнего порога, %", 95]])["floor_margin_pct"] is None


def test_min_prices_floor_uses_floor_margin():
    conn, cur = _cur()
    unit = {"target_margin_pct": 20.0, "overhead_pct": None, "floor_margin_pct": 5.0}
    mp = unit_core.min_prices(cur, _eco(), None, unit)
    assert round(mp[1]["floor"], 2) == 5000.0
    assert round(mp[1]["target"], 2) == 7777.78
    conn.close()


def test_min_prices_floor_is_none_without_floor_margin():
    conn, cur = _cur()
    assert unit_core.min_prices(cur, _eco())[1]["floor"] is None
    conn.close()


def test_floor_excludes_overhead_but_target_includes_it():
    conn, cur = _cur()
    eco = _eco()
    eco["totals"]["overhead_pct"] = 15.0
    unit = {"target_margin_pct": 20.0, "overhead_pct": None, "floor_margin_pct": 5.0}
    mp = unit_core.min_prices(cur, eco, None, unit)
    assert round(mp[1]["floor"], 2) == 5000.0
    assert round(mp[1]["target"], 2) == 17500.0
    conn.close()
