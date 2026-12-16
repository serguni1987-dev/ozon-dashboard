import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from unitka import refresh_sheets as rs


def make_runner(fail=(), timeout=()):
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        module = cmd[2]
        if module in timeout:
            raise subprocess.TimeoutExpired(cmd, 1)
        return SimpleNamespace(returncode=1 if module in fail else 0, stdout="out", stderr="")

    runner.calls = calls
    return runner


class RefreshSheetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name)

    def test_build_command(self):
        self.assertEqual(rs.build_command("m", ["--refresh"], "py"), ["py", "-m", "m", "--refresh"])

    def test_all_ok(self):
        runner = make_runner()
        out = rs.run_all(self.project, runner=runner)
        self.assertEqual(len(runner.calls), 5)
        self.assertEqual(rs.describe(out)[0], "success")
        self.assertFalse((self.project / "app" / ".refresh_sheets.lock").exists())

    def test_partial_failure_continues(self):
        runner = make_runner(fail=("unitka.calc_pulse",))
        out = rs.run_all(self.project, runner=runner)
        self.assertEqual(len(runner.calls), 5)
        level, text = rs.describe(out)
        self.assertEqual(level, "warning")
        self.assertIn("ПУЛЬТ", text)

    def test_timeout_is_error_step(self):
        runner = make_runner(timeout=tuple(module for _, module, _ in rs.STEPS))
        out = rs.run_all(self.project, runner=runner)
        self.assertEqual(rs.describe(out)[0], "error")

    def test_kpi_runs_before_pulse(self):
        runner = make_runner()
        rs.run_all(self.project, runner=runner)
        modules = [c[2] for c in runner.calls]
        self.assertLess(modules.index("unitka.calc_plan_fact"), modules.index("unitka.calc_pulse"))

    def test_cashflow_runs_before_checklist(self):
        runner = make_runner()
        rs.run_all(self.project, runner=runner)
        modules = [c[2] for c in runner.calls]
        self.assertIn("unitka.calc_cashflow", modules)
        self.assertLess(modules.index("unitka.calc_cashflow"), modules.index("unitka.build_checklist"))

    def test_busy_lock(self):
        lock = self.project / "app" / ".refresh_sheets.lock"
        self.assertTrue(rs.acquire_lock(lock))
        runner = make_runner()
        out = rs.run_all(self.project, runner=runner, lock_path=lock)
        self.assertTrue(out["busy"])
        self.assertEqual(runner.calls, [])
        self.assertEqual(rs.describe(out)[0], "warning")

    def test_stale_lock_is_replaced(self):
        lock = self.project / "app" / ".refresh_sheets.lock"
        self.assertTrue(rs.acquire_lock(lock))
        self.assertTrue(rs.acquire_lock(lock, now=time.time() + rs.LOCK_TTL + 1))


if __name__ == "__main__":
    unittest.main()