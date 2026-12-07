import unittest
from datetime import date, datetime

from unitka import upload_summary as u

LINE = "2026-12-07 03:03:54 - INFO - ИТОГ ЗАГРУЗКИ: строк=24480; пропущено=0; период=2026-01-01..2026-12-06"


class UploadSummaryTest(unittest.TestCase):
    def test_parse(self):
        s = u.parse_import_summary("шум\n" + LINE + "\n")
        self.assertEqual(s, {"rows": 24480, "skipped": 0,
                             "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 6)})

    def test_parse_missing_or_empty_period(self):
        self.assertIsNone(u.parse_import_summary("Не нашёл заголовки"))
        self.assertIsNone(u.parse_import_summary(None))
        s = u.parse_import_summary("ИТОГ ЗАГРУЗКИ: строк=0; пропущено=3; период=нет..нет")
        self.assertEqual(s["rows"], 0)
        self.assertIsNone(s["date_to"])

    def test_safe_name(self):
        now = datetime(2026, 12, 7, 3, 30, 5)
        self.assertEqual(u.safe_upload_name("Отчёт 07.12.xlsx", now), "20261207_033005_Отчёт_07_12.xlsx")
        name = u.safe_upload_name("..\\..\\evil/..//x.xlsx", now)
        self.assertNotIn("/", name)
        self.assertNotIn("\\", name)
        self.assertEqual(u.safe_upload_name("", now), "20261207_033005_report.xlsx")

    def test_describe(self):
        s = u.parse_import_summary(LINE)
        self.assertEqual(u.describe_import(0, s, date(2026, 12, 7))[0], "ok")
        self.assertEqual(u.describe_import(0, s, date(2026, 12, 13))[0], "ok")
        self.assertEqual(u.describe_import(0, s, date(2026, 12, 14))[0], "warn")
        self.assertEqual(u.describe_import(1, s, date(2026, 12, 7))[0], "error")
        self.assertEqual(u.describe_import(0, None, date(2026, 12, 7))[0], "error")
        zero = u.parse_import_summary("ИТОГ ЗАГРУЗКИ: строк=0; пропущено=3; период=нет..нет")
        self.assertEqual(u.describe_import(0, zero, date(2026, 12, 7))[0], "error")


if __name__ == "__main__":
    unittest.main()
