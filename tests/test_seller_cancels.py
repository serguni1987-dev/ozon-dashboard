import json
import sqlite3
from datetime import date

from unitka import seller_cancels as sc

TODAY = date(2026, 12, 25)


def make(rows):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE postings_daily (id INTEGER PRIMARY KEY, date TEXT, is_cancelled INTEGER, raw_json TEXT)")
    for i, (day, kind, offer, affect) in enumerate(rows):
        raw = {"products": [{"offer_id": offer}],
               "cancellation": {"cancellation_type": kind, "cancel_reason": "Товар закончился на складе",
                                "affect_cancellation_rating": affect}}
        con.execute("INSERT INTO postings_daily VALUES (?, ?, 1, ?)", (i, day, json.dumps(raw, ensure_ascii=False)))
    return con


def test_seller_cancel_in_window_warns():
    result = sc.summary(make([("2026-12-19", "seller", "C634157", True)]), TODAY)
    assert result["level"] == "warning" and "C634157" in result["text"] and "19.12.2026" in result["text"]


def test_client_old_and_non_rating_cancels_are_ignored():
    rows = [("2026-12-17", "client", "A", True), ("2026-11-28", "seller", "B", True), ("2026-12-20", "seller", "C", False)]
    assert sc.summary(make(rows), TODAY) is None


def test_broken_json_does_not_hide_valid_rows():
    con = make([("2026-12-19", "seller", "C634157", True)])
    con.execute("INSERT INTO postings_daily VALUES (99, '2026-12-20', 1, 'not json')")
    assert "1" in sc.summary(con, TODAY)["text"].split("дн.: ")[1][:2]


def test_missing_table_is_silent():
    assert sc.summary(sqlite3.connect(":memory:"), TODAY) is None
