import sqlite3

from unitka import cost_asof, finance_core, unit_core


def make_db():
    con = sqlite3.connect(":memory:")
    con.executescript("""
    CREATE TABLE product_cost_history (sku INTEGER, date_from TEXT, cost_price REAL, source TEXT, created_at TEXT);
    CREATE TABLE finance_transactions (date TEXT, amount REAL);
    CREATE TABLE monthly_realization_rows (month TEXT, sku INTEGER, offer_id TEXT, item_name TEXT, quantity REAL, raw_json TEXT);
    CREATE TABLE accruals (accrual_id TEXT, date TEXT, sku INTEGER, accrued_category TEXT, sale_price REAL,
                           sale_commission REAL, bonus REAL, coinvestment REAL, raw_json TEXT);
    CREATE TABLE accruals_services (accrual_id TEXT, date TEXT, sku INTEGER, type_id INTEGER, type_name TEXT, amount REAL);
    CREATE TABLE products (sku INTEGER, offer_id TEXT, name TEXT);
    CREATE TABLE stock_daily (date TEXT, sku INTEGER, fbo_present REAL, fbs_present REAL);
    """)
    con.executemany("INSERT INTO product_cost_history VALUES (?,?,?,?,?)",
                    [(1, "2026-01-01", 100.0, "csv", "x"), (1, "2026-12-01", 150.0, "csv", "x")])
    con.execute("INSERT INTO monthly_realization_rows VALUES ('2026-11', 1, 'A', 'Item', 10, NULL)")
    con.execute("INSERT INTO accruals (accrual_id,date,sku,accrued_category,sale_price,sale_commission,bonus,coinvestment,raw_json)"
                " VALUES ('a1','2026-12-05',1,'POSTING',500,-100,0,0,NULL)")
    con.execute("INSERT INTO finance_transactions VALUES ('2026-12-05', 300)")
    return con


def test_cost_on_uses_latest_record_not_after_day():
    cur = make_db().cursor()
    cur.execute("INSERT INTO product_cost_history VALUES (2,'2026-03-01',50,'csv','x')")
    cur.execute("INSERT INTO product_cost_history VALUES (3,'bad',10,'csv','x')")
    steps = cost_asof.load_steps(cur)
    assert cost_asof.cost_on(steps, 1, "2026-11-30") == 100.0
    assert cost_asof.cost_on(steps, 1, "2026-12-01") == 150.0
    assert cost_asof.cost_on(steps, "1", "2026-12-05T10:00:00") == 150.0
    assert cost_asof.cost_on(steps, 1, "2025-12-31") == 100.0
    assert cost_asof.cost_on(steps, 2, "2026-01-01") == 50.0
    assert cost_asof.cost_on(steps, 3, "2026-12-01") == 0.0
    assert cost_asof.cost_on(steps, 99, "2026-12-01") == 0.0


def test_month_end():
    assert cost_asof.month_end("2026-02") == "2026-02-28"
    assert cost_asof.month_end("2028-02") == "2028-02-29"
    assert cost_asof.month_end("2026-11") == "2026-11-30"


def test_pnl_cogs_uses_cost_on_sale_date_and_ignores_later_changes():
    con = make_db()
    cur = con.cursor()
    assert finance_core.ozon_pnl(cur, "2026-11-01", "2027-01-01")["cogs"] == 1150.0
    cur.execute("INSERT INTO product_cost_history VALUES (1,'2026-12-20',175,'csv','x')")
    cur.execute("INSERT INTO product_cost_history VALUES (1,'2027-01-01',200,'csv','x')")
    assert finance_core.ozon_pnl(cur, "2026-11-01", "2027-01-01")["cogs"] == 1150.0
    assert finance_core.ozon_pnl(cur, "2026-11-01", "2026-12-01")["cogs"] == 1000.0


def test_unit_economics_cogs_matches_pnl_with_cost_change():
    con = make_db()
    cur = con.cursor()
    cur.execute("INSERT INTO product_cost_history VALUES (1,'2026-12-20',175,'csv','x')")
    eco = unit_core.sku_economics(cur, "2026-11-01", "2027-01-01")
    assert eco["skus"][1]["cogs"] == 1150.0
    assert eco["totals"]["cogs"] == 1150.0 and eco["totals"]["pnl_cogs"] == 1150.0
    assert eco["skus"][1]["cost_unit"] > 0


def test_inventory_value_uses_cost_on_stock_date():
    con = make_db()
    cur = con.cursor()
    cur.execute("INSERT INTO stock_daily VALUES ('2026-12-10', 1, 2, 1)")
    assert finance_core.inventory_value(cur) == 450.0
    cur.execute("INSERT INTO product_cost_history VALUES (1,'2026-12-20',175,'csv','x')")
    assert finance_core.inventory_value(cur) == 450.0