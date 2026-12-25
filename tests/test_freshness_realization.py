import sqlite3
from datetime import datetime

from unitka import freshness

NOW = datetime(2026, 12, 25, 9, 30)


def status(loaded, error_day=None):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE realization_daily (date TEXT, fetched_at TEXT)")
    con.execute("CREATE TABLE load_log (date TEXT, status TEXT, fetched_at TEXT)")
    con.execute("INSERT INTO realization_daily VALUES ('2026-12-17', ?)", (loaded,))
    con.execute("INSERT INTO load_log VALUES ('2026-12-24', 'ok', ?)", (loaded,))
    if error_day:
        con.execute("INSERT INTO load_log VALUES (?, 'error', ?)", (error_day, loaded))
    return {i["name"]: i for i in freshness.collect(con, NOW)}["Реализация по дням"]["status"]


def test_no_sales_but_loaded_today_is_ok():
    assert status("2026-12-25T09:05:00") == freshness.OK


def test_loader_stopped_is_red():
    assert status("2026-12-18T09:05:00") == freshness.OLD


def test_failed_day_is_flagged():
    assert status("2026-12-25T09:05:00", "2026-12-23") == freshness.STALE
