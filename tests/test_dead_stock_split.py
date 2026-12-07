import sqlite3
import unittest

from unitka import calc_pulse as cp


class DeadStockSplitTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        c = self.con
        c.executescript("""
            CREATE TABLE stock_daily (sku TEXT, date TEXT, fbo_present INT, fbs_present INT);
            CREATE TABLE product_cost_history (sku TEXT, date_from TEXT, cost_price REAL);
            CREATE TABLE accruals (sku TEXT, date TEXT, accrued_category TEXT, sale_price REAL);
            CREATE TABLE postings_daily (sku TEXT, date TEXT, is_cancelled INT);
        """)
        stock = [("A", "2026-10-28"), ("A", "2026-12-07"), ("B", "2026-11-20"), ("B", "2026-12-07"),
                 ("C", "2026-12-07"), ("D", "2026-12-07"), ("E", "2026-12-07")]
        c.executemany("INSERT INTO stock_daily VALUES (?, ?, 1, 0)", stock)
        c.executemany("INSERT INTO product_cost_history VALUES (?, '2026-01-01', ?)",
                      [("A", 100.0), ("B", 100.0), ("C", 200.0), ("D", 300.0)])
        c.executemany("INSERT INTO accruals VALUES (?, ?, 'POSTING', 5000)",
                      [("C", "2026-02-07"), ("D", "2026-12-01")])

    def test_split(self):
        out = cp._dead_stock_split(self.con.cursor(), "2026-12-07")
        self.assertEqual((out["proven_count"], out["proven_sum"]), (1, 200.0))
        self.assertEqual((out["unproven_count"], out["unproven_sum"]), (1, 100.0))
        self.assertEqual(out["history_days"], 40)
        self.assertEqual(out["history_start"], "2026-10-28")

    def test_threshold_makes_unproven_proven(self):
        out = cp._dead_stock_split(self.con.cursor(), "2026-12-07", threshold_days=30)
        self.assertEqual(out["proven_count"], 2)
        self.assertEqual(out["unproven_count"], 0)


if __name__ == "__main__":
    unittest.main()