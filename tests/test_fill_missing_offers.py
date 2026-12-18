import sqlite3

from unitka.update_min_prices import fill_missing_offers


def _conn(column, rows):
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE products ({column} INTEGER, offer_id TEXT)")
    conn.executemany("INSERT INTO products VALUES (?, ?)", rows)
    return conn


def test_fills_only_missing_unique_with_floor():
    conn = _conn("sku", [(1, "A"), (2, "B"), (3, "C1"), (3, "C2"), (4, "D"), (5, "")])
    floors = {1: {"floor": 10.0}, 2: {"floor": 10.0}, 3: {"floor": 10.0}, 4: {"floor": None}, 5: {"floor": 10.0}}
    assert fill_missing_offers(conn, {1: "OLD"}, floors) == {2: "B"}


def test_supports_ozon_sku_column_and_missing_table_columns():
    conn = _conn("ozon_sku", [(7, "G")])
    assert fill_missing_offers(conn, {}, {7: {"floor": 1.0}}) == {7: "G"}
    bare = sqlite3.connect(":memory:")
    bare.execute("CREATE TABLE products (name TEXT)")
    assert fill_missing_offers(bare, {}, {7: {"floor": 1.0}}) == {}