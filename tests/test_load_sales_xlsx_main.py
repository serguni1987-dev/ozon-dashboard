import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openpyxl import Workbook

from unitka import load_sales_xlsx as lx


def junk_xlsx(path):
    wb = Workbook()
    wb.active["A1"] = "junk"
    wb.save(path)


class MainStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def run_main(self, *argv):
        with mock.patch.object(lx, "DOWNLOADS", self.folder), \
                mock.patch.object(sys, "argv", ["load_sales_xlsx", *argv]):
            return lx.main()

    def test_report_without_headers_returns_1(self):
        junk_xlsx(self.folder / "analytics_report_daily_2026-12-07_02_53.xlsx")
        self.assertEqual(self.run_main(), 1)

    def test_file_option_without_headers_returns_1(self):
        path = self.folder / "any.xlsx"
        junk_xlsx(path)
        self.assertEqual(self.run_main("--file", str(path)), 1)

    def test_empty_folder_is_not_an_error(self):
        self.assertIn(self.run_main(), (None, 0))


if __name__ == "__main__":
    unittest.main()