# -*- coding: utf-8 -*-
"""Проверки модулей «Сегодня»: свежесть данных и статусы задач. Без сети и без боевой базы."""
import sqlite3
from datetime import datetime

import pytest

from unitka import checklist, freshness

NOW = datetime(2026, 12, 6, 21, 0, 0)


def make_db():
    con = sqlite3.connect(":memory:")
    con.executescript("""
    CREATE TABLE current_prices (offer_id TEXT, fetched_at TEXT);
    CREATE TABLE stock_daily (date TEXT, sku TEXT);
    CREATE TABLE accruals (date TEXT);
    CREATE TABLE load_log (date TEXT, fetched_at TEXT);
    CREATE TABLE analytics_manual (date TEXT, loaded_at TEXT);
    CREATE TABLE monthly_reports (month TEXT, fetched_at TEXT);
    CREATE TABLE abc_xyz (period TEXT, fetched_at TEXT);
    CREATE TABLE ad_campaigns_daily (date TEXT);
    CREATE TABLE forecast (created_at TEXT);
    """)
    con.execute("INSERT INTO current_prices VALUES ('A','2026-12-06 19:52:32')")
    con.execute("INSERT INTO stock_daily VALUES ('2026-12-06','1')")
    con.execute("INSERT INTO stock_daily VALUES ('2026-10-28','1')")
    con.execute("INSERT INTO accruals VALUES ('2026-12-06')")
    con.execute("INSERT INTO load_log VALUES ('2026-12-06','2026-12-06 19:55:00')")
    con.execute("INSERT INTO analytics_manual VALUES ('2026-11-10','2026-11-11 10:00:00')")
    con.execute("INSERT INTO monthly_reports VALUES ('2026-10','2026-11-03 23:42:19')")
    con.execute("INSERT INTO abc_xyz VALUES ('2026-02-17_2026-11-13','x')")
    con.execute("INSERT INTO forecast VALUES ('2026-12-06T19:55:58.846444')")
    return con


def by_name(items):
    return {i["name"]: i for i in freshness.collect(make_db(), NOW)}


def test_fresh_snapshot_is_ok_and_shows_load_time():
    it = by_name(None)["Цены и индекс цен"]
    assert it["status"] == freshness.OK
    assert it["loaded_at"] == "06.12.2026 19:52"


def test_daily_table_period_and_status():
    it = by_name(None)["Остатки по дням"]
    assert (it["period_from"], it["period_to"]) == ("28.10.2026", "06.12.2026")
    assert it["status"] == freshness.OK


def test_loaded_at_taken_from_load_log_for_accruals():
    assert by_name(None)["Начисления Ozon (деньги)"]["loaded_at"] == "06.12.2026 19:55"


def test_manual_analytics_is_flagged_old():
    it = by_name(None)["Воронка и аналитика (вручную)"]
    assert it["mode"] == "вручную" and it["status"] == freshness.OLD
    assert it["period_to"] == "10.11.2026"


def month_status(day, with_november):
    con = make_db()
    if with_november:
        con.execute("INSERT INTO monthly_reports VALUES ('2026-11','2026-12-06 22:00:18')")
    items = {i["name"]: i for i in freshness.collect(con, datetime(2026, 12, day, 9, 0))}
    return items["Месячный отчёт о реализации"]["status"]


def test_monthly_report_status_by_day_of_month():
    assert month_status(3, False) == freshness.OK        # отчёт ещё не обязан быть
    assert month_status(6, False) == freshness.STALE     # Ozon выпускает до 8-го
    assert month_status(10, False) == freshness.OLD      # отчёта нет и ждать уже поздно
    assert month_status(6, True) == freshness.OK


def test_period_table_uses_end_of_latest_period():
    it = by_name(None)["ABC/XYZ"]
    assert it["period_to"] == "13.11.2026" and it["status"] == freshness.STALE


def test_empty_and_missing_tables_do_not_crash():
    items = by_name(None)
    assert items["Реклама (Performance API)"]["status"] == freshness.EMPTY
    assert items["Отзывы"]["status"] == freshness.MISSING
    assert freshness.summary(list(items.values()))[freshness.MISSING] >= 1


def test_iso_timestamp_with_microseconds_is_parsed():
    it = by_name(None)["Прогноз продаж"]
    assert it["status"] == freshness.OK


def test_collect_never_writes():
    con = make_db()
    before = con.total_changes
    freshness.collect(con, NOW)
    assert con.total_changes == before


def test_checklist_roundtrip_and_history(tmp_path):
    path = str(tmp_path / "checklist.db")
    assert checklist.get_all(path) == {}
    checklist.set_status(path, "price_below_min", "123", checklist.IN_PROGRESS, "звоню в Ozon", now=NOW)
    checklist.set_status(path, "price_below_min", "123", checklist.DONE, now=NOW)
    state = checklist.get_all(path)[("price_below_min", "123")]
    assert state["status"] == checklist.DONE
    con = sqlite3.connect(path)
    assert con.execute("SELECT COUNT(*) FROM task_log").fetchone()[0] == 2


def test_checklist_rejects_unknown_status(tmp_path):
    with pytest.raises(ValueError):
        checklist.set_status(str(tmp_path / "c.db"), "r", "1", "finished")


def test_done_task_returns_after_recalculation():
    rec = {"status": checklist.DONE, "note": "", "updated_at": "2026-12-04 10:00:00"}
    assert checklist.effective_state(rec, NOW) == checklist.RETURNED
    rec["updated_at"] = "2026-12-06 09:00:00"
    assert checklist.effective_state(rec, NOW) == checklist.DONE
    assert checklist.effective_state(None, NOW) == checklist.NEW
