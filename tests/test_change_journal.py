import sqlite3

from unitka import actions_apply, base_price_apply, log_change

ITEMS = [{"offer_id": "A", "price": "100", "old_price": "150", "min_price": "90"},
         {"offer_id": "B", "price": "200", "old_price": "300", "min_price": "180"}]
BEFORE = {"A": {"price": 80.0, "old_price": 150.0, "min_price": 0.0},
          "B": {"price": 200.0, "old_price": 300.0, "min_price": 180.0}}


def test_actions_entries():
    rows = [{"offer_id": "A", "product_id": 1, "action": "Акция", "action_price": 9025.0}]
    entry = actions_apply.journal_entries(rows, "C:/x/actions_remove_1.json")[0]
    assert entry["sku"] == "A" and entry["field"] == "promo" and "actions_remove_1.json" in entry["comment"]


def test_price_entries_skip_unchanged_and_problems():
    result = {"sent": 2, "failed": [], "problems": ["B"], "aborted": [], "journal": ""}
    entries = base_price_apply.journal_entries(ITEMS, BEFORE, result)
    assert [(e["sku"], e["field"], e["old"], e["new"]) for e in entries] == [
        ("A", "price", 80.0, 100.0), ("A", "min_price", 0.0, 90.0)]


def test_price_entries_empty_when_aborted_or_failure_unknown():
    assert base_price_apply.journal_entries(ITEMS, BEFORE, {"sent": 0, "aborted": ["A"], "failed": [], "problems": []}) == []
    unknown = {"sent": 2, "failed": [{"error": "bad response"}], "problems": [], "aborted": []}
    assert base_price_apply.journal_entries(ITEMS, BEFORE, unknown) == []


def test_log_many_writes_rows(tmp_path):
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE change_log (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, sku TEXT, field TEXT, "
                "old_value TEXT, new_value TEXT, source TEXT, comment TEXT)")
    con.commit()
    con.close()
    assert log_change.log_many([{"sku": "A", "field": "price", "old": 80.0, "new": 100.0}], str(db)) == (1, "")
    row = sqlite3.connect(db).execute("SELECT sku, field, old_value, new_value, source FROM change_log").fetchone()
    assert row == ("A", "price", "80.0", "100.0", "manual")


def test_log_many_never_raises(tmp_path):
    count, error = log_change.log_many([{"sku": "A", "field": "price"}], str(tmp_path / "no" / "x.db"))
    assert count == 0 and error
