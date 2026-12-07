import sqlite3
import unittest

from unitka import calc_action_plan as cp
from unitka import calc_pulse


def make_con():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE accruals(sku INTEGER, date TEXT, accrued_category TEXT, sale_price REAL)")
    con.execute("CREATE TABLE postings_daily(sku INTEGER, date TEXT, is_cancelled INTEGER)")
    con.execute("CREATE TABLE realization_daily(sku INTEGER, date TEXT, is_return INTEGER)")
    return con


class LastSaleDatesTest(unittest.TestCase):
    def setUp(self):
        self.con = make_con()
        self.addCleanup(self.con.close)

    def test_realization_later_than_accruals_wins(self):
        self.con.execute("INSERT INTO accruals VALUES (1, '2026-02-07', 'POSTING', 100)")
        self.con.execute("INSERT INTO realization_daily VALUES (1, '2026-09-08', 0)")
        self.assertEqual(cp._last_sale_dates(self.con.cursor())["1"], "2026-09-08")

    def test_accruals_later_than_realization_wins(self):
        self.con.execute("INSERT INTO accruals VALUES (1, '2026-11-20', 'POSTING', 100)")
        self.con.execute("INSERT INTO realization_daily VALUES (1, '2026-09-08', 0)")
        self.assertEqual(cp._last_sale_dates(self.con.cursor())["1"], "2026-11-20")

    def test_returns_are_not_sales(self):
        self.con.execute("INSERT INTO realization_daily VALUES (1, '2026-11-30', 1)")
        self.assertNotIn("1", cp._last_sale_dates(self.con.cursor()))

    def test_missing_realization_table_is_ok(self):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.execute("CREATE TABLE accruals(sku INTEGER, date TEXT, accrued_category TEXT, sale_price REAL)")
        con.execute("INSERT INTO accruals VALUES (5, '2026-05-29', 'POSTING', 10)")
        self.assertEqual(cp._last_sale_dates(con.cursor()), {"5": "2026-05-29"})


class DeadStockSplitRealizationTest(unittest.TestCase):
    def test_realization_only_sales_are_respected(self):
        con = make_con()
        self.addCleanup(con.close)
        con.execute("CREATE TABLE stock_daily(date TEXT, sku INTEGER, fbo_present INTEGER, fbs_present INTEGER)")
        con.execute("CREATE TABLE product_cost_history(sku INTEGER, date_from TEXT, cost_price REAL)")
        for sku, cost in ((1, 100.0), (2, 200.0), (3, 300.0)):
            con.execute("INSERT INTO product_cost_history VALUES (?, '2026-01-01', ?)", (sku, cost))
            for day in ("2026-10-28", "2026-12-07"):
                con.execute("INSERT INTO stock_daily VALUES (?, ?, 1, 0)", (day, sku))
        con.execute("INSERT INTO realization_daily VALUES (1, '2026-11-05', 0)")
        con.execute("INSERT INTO realization_daily VALUES (2, '2026-09-08', 0)")
        out = calc_pulse._dead_stock_split(con.cursor(), "2026-12-07")
        self.assertEqual((out["proven_count"], out["proven_sum"]), (1, 200.0))
        self.assertEqual((out["unproven_count"], out["unproven_sum"]), (1, 300.0))


if __name__ == "__main__":
    unittest.main()