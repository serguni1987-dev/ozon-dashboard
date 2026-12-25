import importlib.util
import sqlite3
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "fcp_history", Path(__file__).resolve().parent.parent / "app" / "fetch_current_prices.py")
fcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fcp)


def _row(price, stamp):
    return ("A", 1, price, 150.0, None, price, None, "RUB", None, 52.0, 52.0, "", None, None, None, stamp)


class PriceHistoryTest(unittest.TestCase):
    def test_one_snapshot_per_day(self):
        con = sqlite3.connect(":memory:")
        fcp._replace_snapshot(con, [_row(100.0, "2026-12-24 10:00:00")])
        fcp._replace_snapshot(con, [_row(120.0, "2026-12-24 20:00:00")])
        rows = con.execute("SELECT snapshot_date, offer_id, price FROM price_history").fetchall()
        self.assertEqual(rows, [("2026-12-24", "A", 120.0)])
        fcp._replace_snapshot(con, [_row(130.0, "2026-12-25 09:00:00")])
        rows = con.execute("SELECT snapshot_date, price FROM price_history ORDER BY snapshot_date").fetchall()
        self.assertEqual(rows, [("2026-12-24", 120.0), ("2026-12-25", 130.0)])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM current_prices").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
