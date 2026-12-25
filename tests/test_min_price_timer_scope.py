import sqlite3

from unitka import min_price_timer as timer


def test_limit_offers_covers_all_priced_limits():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE current_prices (offer_id TEXT, min_price REAL)")
    con.executemany("INSERT INTO current_prices VALUES (?, ?)",
                    [("A", 100.0), ("B", 0.0), ("C", None), ("D", 50.0)])
    assert timer.limit_offers(con, ["D", "E", ""]) == ["A", "D", "E"]
