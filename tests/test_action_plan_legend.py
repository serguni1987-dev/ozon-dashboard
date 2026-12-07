import inspect
import unittest

from unitka import calc_action_plan as ap


def merges(reqs):
    return [r["mergeCells"]["range"] for r in reqs if "mergeCells" in r]


class LegendRowTest(unittest.TestCase):
    def test_legend_text_explains_effect_and_kind(self):
        self.assertIn("Эффект", ap.LEGEND)
        self.assertIn("Вид оценки", ap.LEGEND)

    def test_legend_sits_above_data_zone(self):
        self.assertEqual(ap.DATA_START_ROW, 3)

    def test_legend_row_is_merged_across_all_columns(self):
        reqs = ap.data_format_requests(7, 200, [1, 2])
        legend = [m for m in merges(reqs) if m["startRowIndex"] == 2]
        self.assertEqual(len(legend), 1)
        self.assertEqual((legend[0]["startColumnIndex"], legend[0]["endColumnIndex"]), (0, ap.N_COLS))

    def test_background_reset_does_not_touch_legend(self):
        reqs = ap.data_format_requests(7, 200, [1, 2])
        for r in reqs:
            rc = r.get("repeatCell")
            if rc and rc["fields"] == "userEnteredFormat.backgroundColor":
                self.assertGreaterEqual(rc["range"]["startRowIndex"], ap.DATA_START_ROW)

    def test_legend_is_written_to_third_row(self):
        self.assertIn("[LEGEND]", inspect.getsource(ap.main))


if __name__ == "__main__":
    unittest.main()