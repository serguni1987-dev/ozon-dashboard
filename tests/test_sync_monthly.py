import contextlib
import csv
import importlib.util
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("sync_monthly_under_test", ROOT / "app" / "sync_monthly.py")
sm = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sm)

NEEDED = ["row_number", "item_sku", "item_offer_id", "item_barcode", "item_name", "commission_ratio",
          "seller_price_per_instance", "delivery_commission_quantity"] + [
    p + "_" + s for p in ("delivery_commission", "return_commission")
    for s in ("amount", "bonus", "standard_fee", "total", "bank_coinvestment",
              "pick_up_point_coinvestment", "stars")]
COLUMNS = list(dict.fromkeys(list(sm.REQUIRED_COLUMNS) + NEEDED))
EXTRA = {"DocDate": "2026-11-30", "StartDate": "2026-11-01", "StopDate": "2026-11-30"}


def make_row(**over):
    row = {c: "0" for c in COLUMNS}
    row.update(row_number="1", item_sku="123", item_offer_id="OFFER1", item_barcode="b1", item_name="Item",
               commission_ratio="0.1", seller_price_per_instance="1000", delivery_commission_quantity="1",
               delivery_commission_amount="1000", delivery_commission_standard_fee="150",
               delivery_commission_total="150")
    row.update(over)
    return row


def make_csv(rows, columns=None):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns or COLUMNS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def fetcher(rows, number="21556933", extra=None, columns=None):
    text = make_csv(rows, columns)
    info = dict(EXTRA if extra is None else extra)
    return lambda year, month: (number, dict(info), text)


class RunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = str(Path(tmp.name) / "t.db")

    def run_month(self, fetch, **kw):
        with contextlib.redirect_stdout(io.StringIO()):
            return sm.run("2026-11", db_path=self.db, fetch=fetch, **kw)

    def query(self, sql):
        with contextlib.closing(sqlite3.connect(self.db)) as con:
            return con.execute(sql).fetchall()

    def count(self, table):
        return self.query("SELECT COUNT(*) FROM " + table)[0][0]

    def test_success_saves_header_and_rows(self):
        self.assertEqual(self.run_month(fetcher([make_row()])), 0)
        number, sale, tax, net = self.query(
            "SELECT report_number, sale_price_sum, tax_15, net_profit FROM monthly_reports WHERE month='2026-11'")[0]
        self.assertEqual(number, "21556933")
        self.assertAlmostEqual(sale, 1000.0)
        self.assertAlmostEqual(tax, 150.0)
        self.assertAlmostEqual(net, 700.0)
        self.assertEqual(self.count("monthly_realization_rows"), 1)

    def test_existing_month_without_force_is_preserved(self):
        self.run_month(fetcher([make_row()]))
        second = Mock(side_effect=AssertionError("fetch must not be called"))
        self.assertEqual(self.run_month(second), 0)
        second.assert_not_called()
        self.assertEqual(self.query("SELECT report_number FROM monthly_reports"), [("21556933",)])

    def test_force_replaces_month(self):
        self.run_month(fetcher([make_row()]))
        rows = [make_row(), make_row(row_number="2", item_sku="456")]
        self.run_month(fetcher(rows, number="222"), force=True)
        number, sale = self.query("SELECT report_number, sale_price_sum FROM monthly_reports")[0]
        self.assertEqual(number, "222")
        self.assertAlmostEqual(sale, 2000.0)
        self.assertEqual(self.count("monthly_realization_rows"), 2)

    def test_force_failure_keeps_old_data(self):
        self.run_month(fetcher([make_row()]))
        with self.assertRaises(ValueError):
            self.run_month(fetcher([make_row(item_sku="abc")], number="999"), force=True)
        self.assertEqual(self.query("SELECT report_number FROM monthly_reports"), [("21556933",)])
        self.assertEqual(self.query("SELECT sku FROM monthly_realization_rows"), [(123,)])

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.run_month(fetcher([make_row()]), dry_run=True), 0)
        self.assertEqual(self.count("monthly_reports"), 0)
        self.assertEqual(self.count("monthly_realization_rows"), 0)

    def test_dry_run_does_not_touch_existing_month(self):
        self.run_month(fetcher([make_row()]))
        rows = [make_row(), make_row(row_number="2", item_sku="456")]
        self.run_month(fetcher(rows, number="777"), dry_run=True)
        self.assertEqual(self.query("SELECT report_number FROM monthly_reports"), [("21556933",)])
        self.assertEqual(self.count("monthly_realization_rows"), 1)

    def test_empty_report_is_not_success(self):
        with self.assertRaises(RuntimeError):
            self.run_month(fetcher([]))
        self.assertEqual(self.count("monthly_reports"), 0)

    def test_missing_column_is_error(self):
        columns = [c for c in COLUMNS if c != sm.REQUIRED_COLUMNS[0]]
        with self.assertRaises(RuntimeError):
            self.run_month(fetcher([make_row()], columns=columns))
        self.assertEqual(self.count("monthly_reports"), 0)

    def test_bad_and_fractional_quantity_are_errors(self):
        for qty in ("bad", "1.5"):
            with self.subTest(qty=qty), self.assertRaises(ValueError):
                self.run_month(fetcher([make_row(delivery_commission_quantity=qty)]))
        self.assertEqual(self.count("monthly_reports"), 0)

    def test_report_number_mismatch_is_error(self):
        with self.assertRaises(RuntimeError):
            self.run_month(fetcher([make_row()], extra=dict(EXTRA, Number="999")))
        self.assertEqual(self.count("monthly_reports"), 0)


class CalcTests(unittest.TestCase):
    def test_return_row_is_subtracted(self):
        calc = sm.calc_row(make_row(return_commission_amount="500", return_commission_total="75",
                                    return_commission_standard_fee="75"))
        self.assertEqual(calc["is_return"], 1)
        self.assertAlmostEqual(calc["sale_price"], 500.0)
        self.assertAlmostEqual(calc["total_held"], 75.0)

    def test_to_float(self):
        self.assertEqual(sm.to_float("1 234,5"), 1234.5)
        self.assertEqual(sm.to_float(None), 0.0)
        for bad in (True, "nan", "inf", "x"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                sm.to_float(bad)


class ApiTests(unittest.TestCase):
    ENV = {"OZON_CLIENT_ID": "id", "OZON_API_KEY": "key"}

    def reports(self, *items):
        return {"reports": [{"number": n, "from": f, "to": t} for n, f, t in items]}

    def test_http_error_and_bad_json(self):
        with patch.dict(os.environ, self.ENV):
            with patch.object(sm.requests, "post", return_value=Mock(status_code=503, text="down")):
                with self.assertRaises(RuntimeError):
                    sm.api_post("/x", {})
            bad = Mock(status_code=200)
            bad.json.return_value = []
            with patch.object(sm.requests, "post", return_value=bad):
                with self.assertRaises(RuntimeError):
                    sm.api_post("/x", {})

    def test_missing_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                sm.api_post("/x", {})

    def test_find_report_number(self):
        exact = self.reports(("21556933", "2026-11-1", "2026-11-30"))
        with patch.object(sm, "api_post", return_value=exact):
            self.assertEqual(sm.find_report_number(2026, 11), "21556933")
        double = self.reports(("1", "2026-11-01", "2026-11-30"), ("2", "2026-11-01", "2026-11-30"))
        other = self.reports(("3", "2026-10-01", "2026-10-31"))
        for data in (double, other, {"reports": []}, {}):
            with self.subTest(data=data), patch.object(sm, "api_post", return_value=data):
                with self.assertRaises(RuntimeError):
                    sm.find_report_number(2026, 11)

    def test_request_report_polls_until_success(self):
        done = {"result": {"status": "success", "file": "http://f",
                           "additional_data": [{"key": "DocDate", "value": "2026-11-30"}]}}
        calls = [{"code": "c1"}, {"result": {"status": "processing"}}, done]
        with patch.object(sm, "api_post", side_effect=calls), patch.object(sm.time, "sleep"):
            url, extra = sm.request_report("21556933")
        self.assertEqual(url, "http://f")
        self.assertEqual(extra, {"DocDate": "2026-11-30"})

    def test_request_report_failed_status_and_timeout(self):
        failed = [{"code": "c1"}, {"result": {"status": "failed", "error": "e"}}]
        with patch.object(sm, "api_post", side_effect=failed):
            with self.assertRaises(RuntimeError):
                sm.request_report("1")

        def always_processing(path, body, timeout=60):
            return {"code": "c"} if "create" in path else {"result": {"status": "processing"}}

        with patch.object(sm, "api_post", side_effect=always_processing), \
                patch.object(sm.time, "sleep"), patch.object(sm, "POLL_LIMIT_SECONDS", 0):
            with self.assertRaises(RuntimeError):
                sm.request_report("1")

    def test_download_csv_sends_no_ozon_keys(self):
        good = Mock(status_code=200, content="a,b\n1,2\n".encode("utf-8-sig"))
        with patch.object(sm.requests, "get", return_value=good) as get:
            self.assertEqual(sm.download_csv("http://f"), "a,b\n1,2\n")
        self.assertNotIn("headers", get.call_args.kwargs)
        with patch.object(sm.requests, "get", return_value=Mock(status_code=404)):
            with self.assertRaises(RuntimeError):
                sm.download_csv("http://f")


if __name__ == "__main__":
    unittest.main()
