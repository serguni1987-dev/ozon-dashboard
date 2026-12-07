import unittest

from unitka import calc_plan_fact as pf


class FakeWs:
    def __init__(self):
        self.values = None

    def clear(self):
        pass

    def update(self, values=None, range_name=None, value_input_option=None):
        self.values = values


class FakeSh:
    def __init__(self, ws):
        self.ws = ws

    def worksheet(self, title):
        return self.ws


class DeadStockForecastTest(unittest.TestCase):
    def test_stock_level_is_not_extrapolated(self):
        ws = FakeWs()
        fact = {"days_passed": 6, "days_in_month": 31, "dead_stock_value": 42882.0}
        pf.write_kpi(FakeSh(ws), "2026-12", {"dead_stock_value": 30000.0}, fact)
        row = next(r for r in ws.values if r[0] == "Неликвид в товаре")
        self.assertEqual(row[1], 30000.0)
        self.assertEqual(row[2], 42882.0)
        self.assertEqual(row[3], 42882.0)
        self.assertEqual(row[4], 12882.0)
        self.assertEqual(row[5], 42.9)

    def test_row_without_plan_keeps_fact_in_third_column(self):
        ws = FakeWs()
        fact = {"days_passed": 6, "days_in_month": 31, "dead_stock_value": 42882.0}
        pf.write_kpi(FakeSh(ws), "2026-12", {}, fact)
        row = next(r for r in ws.values if r[0] == "Неликвид в товаре")
        self.assertEqual(row[2], 42882.0)


if __name__ == "__main__":
    unittest.main()