import inspect
import unittest

from unitka import calc_plan_fact as pf
from unitka import calc_strategy as cs

KEY = "dead_stock_value"


class DeadStockValueMetricTest(unittest.TestCase):
    def kpi_entry(self):
        return next(item for item in pf.KPI_LIST if item[0] == KEY)

    def goal(self, target):
        return {"name": "t", "metric_key": KEY, "target": target, "deadline": "2026-12-31", "comment": ""}

    def test_kpi_and_strategy_names_match(self):
        self.assertEqual(self.kpi_entry()[1], cs.STRATEGY_METRICS[KEY][0])

    def test_direction_and_unit(self):
        _, _, unit, direction = self.kpi_entry()
        self.assertEqual((unit, direction), ("₽", "down"))
        self.assertEqual(cs.STRATEGY_METRICS[KEY][1:], ("down", "₽"))

    def test_calc_fact_returns_value(self):
        self.assertIn('"dead_stock_value"', inspect.getsource(pf.calc_fact))

    def test_above_target_is_not_reached(self):
        name = cs.STRATEGY_METRICS[KEY][0]
        out = cs.calc_progress([self.goal(30000.0)], {name: 42882.0})[0]
        self.assertEqual(out["current"], 42882.0)
        self.assertNotIn("достигнуто", out["status"])
        self.assertAlmostEqual(out["progress"], 70.0, places=1)

    def test_at_or_below_target_is_reached(self):
        name = cs.STRATEGY_METRICS[KEY][0]
        out = cs.calc_progress([self.goal(30000.0)], {name: 25000.0})[0]
        self.assertIn("достигнуто", out["status"])
        self.assertEqual(out["progress"], 100.0)


if __name__ == "__main__":
    unittest.main()