import inspect
import unittest

from unitka import load_sales_xlsx as lx


def days(*pairs):
    out = []
    for day, n in pairs:
        out += [f"2026-12-{day:02d}"] * n
    return out


class IncompleteLastDayTest(unittest.TestCase):
    def test_normal_report_has_no_gap(self):
        rows = days((1, 900), (2, 905), (3, 910), (4, 903), (5, 905))
        self.assertIsNone(lx.incomplete_last_day(rows))

    def test_partial_last_day_is_found(self):
        rows = days((1, 900), (2, 900), (3, 900), (4, 900), (5, 85))
        last, count, median = lx.incomplete_last_day(rows)
        self.assertEqual((last, count), ("2026-12-05", 85))
        self.assertAlmostEqual(median, 900)

    def test_exactly_half_is_ok(self):
        rows = days((1, 900), (2, 900), (3, 900), (4, 450))
        self.assertIsNone(lx.incomplete_last_day(rows))

    def test_too_few_days_is_not_judged(self):
        self.assertIsNone(lx.incomplete_last_day(days((1, 900), (2, 10))))
        self.assertIsNone(lx.incomplete_last_day(days((1, 10))))

    def test_empty_and_none_dates_are_ignored(self):
        self.assertIsNone(lx.incomplete_last_day([]))
        self.assertIsNone(lx.incomplete_last_day([None, None, ""]))
        rows = days((1, 900), (2, 900), (3, 900), (4, 85)) + [None] * 5
        self.assertEqual(lx.incomplete_last_day(rows)[0], "2026-12-04")

    def test_wired_into_load_file(self):
        self.assertIn("incomplete_last_day(row_dates)", inspect.getsource(lx.load_file))


if __name__ == "__main__":
    unittest.main()