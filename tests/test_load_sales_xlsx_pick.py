import os
import tempfile
import unittest
from pathlib import Path

from unitka import load_sales_xlsx as lx


def touch(folder, name, mtime):
    path = Path(folder) / name
    path.write_bytes(b"x")
    os.utime(path, (mtime, mtime))
    return path


class PickLatestReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def test_report_beats_newer_stray_file(self):
        report = touch(self.folder, "analytics_report_daily_2026-12-07_02_53.xlsx", 1000)
        touch(self.folder, "20261207_034759_stray.xlsx", 2000)
        self.assertEqual(lx.pick_latest_report(self.folder), report)

    def test_newest_report_among_reports(self):
        touch(self.folder, "analytics_report_daily_2026-11-11_00_24.xlsx", 1000)
        newer = touch(self.folder, "analytics_report_daily_2026-12-07_02_53.xlsx", 2000)
        self.assertEqual(lx.pick_latest_report(self.folder), newer)

    def test_fallback_to_newest_xlsx_when_no_report(self):
        touch(self.folder, "old.xlsx", 1000)
        newer = touch(self.folder, "new.xlsx", 2000)
        self.assertEqual(lx.pick_latest_report(self.folder), newer)

    def test_empty_folder_returns_none(self):
        self.assertIsNone(lx.pick_latest_report(self.folder))


if __name__ == "__main__":
    unittest.main()