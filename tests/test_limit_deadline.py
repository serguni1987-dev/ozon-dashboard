import sqlite3
from datetime import datetime, timezone

from unitka import limit_deadline as ld
from unitka import min_price_timer as timer

NOW = datetime(2026, 12, 25, 9, 30, tzinfo=timezone.utc)


def groups(*dates, inactive=0):
    return {"renew": [(f"A{i}", i, d) for i, d in enumerate(dates)], "ok": [],
            "inactive": [(f"I{i}", 100 + i, "") for i in range(inactive)]}


def snapshot(data, when=NOW):
    con = sqlite3.connect(":memory:")
    ld.save_snapshot(con, data, when)
    return con


def test_far_deadline_has_no_banner():
    assert ld.summary(snapshot(groups("2027-01-18T10:00:00Z")), NOW) is None


def test_warning_within_week():
    result = ld.summary(snapshot(groups("2026-12-30T10:00:00Z", "2027-01-18T10:00:00Z")), NOW)
    assert result["level"] == "warning" and "30.12.2026" in result["text"] and "1 SKU из 2" in result["text"]


def test_error_when_close_or_expired():
    assert ld.summary(snapshot(groups("2026-12-27T10:00:00.123Z")), NOW)["level"] == "error"
    assert ld.summary(snapshot(groups("2026-12-24T10:00:00Z")), NOW)["level"] == "error"


def test_inactive_ignored_and_empty_read_keeps_snapshot():
    con = snapshot(groups("2027-01-18T10:00:00Z", inactive=3))
    assert ld.summary(con, NOW) is None
    assert ld.save_snapshot(con, {"renew": [], "ok": [], "inactive": []}, NOW) == 0
    assert con.execute("SELECT COUNT(*) FROM limit_timer").fetchone()[0] == 4


def test_stale_snapshot_warns():
    old = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    result = ld.summary(snapshot(groups("2027-01-18T10:00:00Z"), old), NOW)
    assert result["level"] == "warning" and "20.12.2026" in result["text"]


def test_missing_table_is_silent():
    assert ld.summary(sqlite3.connect(":memory:"), NOW) is None


def test_cli_save_flag(monkeypatch):
    calls = []
    monkeypatch.setattr(timer, "run", lambda days, send, inactive_out=None, save=False, reactivate=False: calls.append(save) or 0)
    assert timer.main(["--save"]) == 0 and calls == [True]
