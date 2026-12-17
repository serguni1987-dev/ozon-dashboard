import sqlite3

from unitka import unit_core


def _setup():
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute("CREATE TABLE products (sku INTEGER, offer_id TEXT, name TEXT)")
    cur.execute("CREATE TABLE current_prices (offer_id TEXT, price REAL, marketing_price REAL, "
                "sales_percent_fbs REAL, sales_percent_fbo REAL, fetched_at TEXT)")
    cur.execute("INSERT INTO products VALUES (1, 'A', 'n')")
    cur.execute("INSERT INTO current_prices VALUES ('A', 6493, 4091, 52, 52, '2026-12-17')")
    return conn, cur


def _eco():
    base = {"offer_id": "", "name": "", "delivered": 10.0, "returned": 0.0, "units": 10.0,
            "income": 10000.0, "commission": 4000.0, "svc_fixed": 1000.0, "svc_pct": 0.0,
            "cost_unit": 2000.0, "cogs": 20000.0, "stock": 1}
    totals = {"overhead_pct": 0.0, "svc_pct_pct": 0.0, "commission_pct": 44.0, "fixed_per_unit": 100.0}
    return {"skus": {1: dict(base), 2: dict(base)}, "totals": totals}


def test_load_prices_prefers_seller_price_over_marketing_price():
    conn, cur = _setup()
    assert unit_core.load_prices(cur)[1]["price"] == 6493.0
    conn.close()


def test_min_prices_uses_seller_price_and_current_tariff_fallback():
    conn, cur = _setup()
    mp = unit_core.min_prices(cur, _eco())
    assert round(mp[1]["min_direct"], 2) == 4468.09
    assert mp[1]["price"] == 6493.0
    assert mp[1]["headroom_pct"] > 0
    assert mp[2]["commission_pct"] == 52.0
    assert round(mp[2]["min_direct"], 2) == 4468.09
    conn.close()
