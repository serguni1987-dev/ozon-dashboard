import sqlite3
from datetime import datetime, timezone

from unitka import actions_watch as aw

NOW = datetime(2026, 12, 25, 9, 30, tzinfo=timezone.utc)


def pair(aid, title, pid, price, act, limit):
    return ({"id": aid, "title": title, "action_type": "X"},
            {"id": pid, "price": price, "action_price": act, "min_seller_price": limit})


def row(below_cost=0):
    return {"action_id": 1, "action": "Распродажа стока", "offer_id": "OCP00224", "base_price": 24789.0,
            "action_price": 9699.0, "limit": 20916.0, "below_limit": 1, "below_cost": below_cost}


def snapshot(rows, total, when=NOW):
    con = sqlite3.connect(":memory:")
    aw.save_snapshot(con, rows, total, when)
    return con


def test_flagged_marks_below_limit_and_below_cost():
    pairs = [pair(1, "Распродажа стока", 10, 24789, 9699, 20916), pair(1, "Распродажа стока", 11, 5000, 4000, 3000),
             pair(2, "Акция", 12, 5000, 2000, 0)]
    offers = {10: "OCP00224", 11: "OK1", 12: "LOSS1"}
    rows, total = aw.flagged(pairs, offers, {"OCP00224": 6284.0, "LOSS1": 3000.0})
    assert total == 3
    assert sorted((r["offer_id"], r["below_limit"], r["below_cost"]) for r in rows) == [("LOSS1", 0, 1), ("OCP00224", 1, 0)]


def test_banner_levels_and_text():
    warning = aw.summary(snapshot([row()], 40), NOW)
    assert warning["level"] == "warning" and "OCP00224" in warning["text"] and "из 40 товаров" in warning["text"]
    assert aw.summary(snapshot([row(below_cost=1)], 40), NOW)["level"] == "error"


def test_no_flagged_rows_no_banner():
    assert aw.summary(snapshot([], 0), NOW) is None


def test_stale_snapshot_warns():
    old = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    result = aw.summary(snapshot([], 5, old), NOW)
    assert result["level"] == "warning" and "20.12.2026" in result["text"]


def test_save_replaces_previous_snapshot():
    con = snapshot([row(), row()], 10)
    aw.save_snapshot(con, [row()], 9, NOW)
    assert con.execute("SELECT COUNT(*) FROM actions_watch").fetchone()[0] == 1


def test_missing_tables_are_silent():
    assert aw.summary(sqlite3.connect(":memory:"), NOW) is None
