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


class PrefixedUploadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def test_prefixed_upload_copy_is_a_report(self):
        touch(self.folder, "analytics_report_daily_2026-11-11_00_24.xlsx", 1000)
        newest = touch(self.folder, "20261207_034706_analytics_report_daily_2026-12-07_02_53.xlsx", 2000)
        touch(self.folder, "20261207_034759_stray.xlsx", 3000)
        self.assertEqual(lx.pick_latest_report(self.folder), newest)

    def test_unprefixed_original_still_matches(self):
        original = touch(self.folder, "analytics_report_daily_2026-12-07_02_53.xlsx", 2000)
        touch(self.folder, "20261207_034759_stray.xlsx", 3000)
        self.assertEqual(lx.pick_latest_report(self.folder), original)


if __name__ == "__main__":
    unittest.main()