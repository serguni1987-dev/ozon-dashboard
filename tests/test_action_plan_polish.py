import pytest

from unitka import calc_action_plan as ap
from unitka import rules as r


def borders(reqs):
    return [x["updateBorders"] for x in reqs if "updateBorders" in x]


def style(b, side):
    return b.get(side, {}).get("style")


def solid_rows(reqs):
    return [b["range"]["startRowIndex"] for b in borders(reqs) if style(b, "top") == "SOLID"]


def test_separator_only_between_different_skus():
    reqs = ap.data_format_requests(9, 200, [1, 2, 2, 2], ["a", "a", "b", "b"])
    assert solid_rows(reqs) == [ap.DATA_START_ROW + 2]


def test_no_separators_without_skus():
    assert solid_rows(ap.data_format_requests(9, 200, [1, 2])) == []


def test_old_borders_cleared_before_drawing():
    reqs = ap.data_format_requests(9, 200, [1, 2], ["a", "b"])
    bs = [i for i, x in enumerate(reqs) if "updateBorders" in x]
    kinds = [style(reqs[i]["updateBorders"], "top") for i in bs]
    assert kinds[0] == "NONE" and "SOLID" in kinds


def test_data_zone_aligned_top():
    reqs = ap.data_format_requests(9, 200, [1])
    found = [x["repeatCell"] for x in reqs if "repeatCell" in x
             and x["repeatCell"]["fields"] == "userEnteredFormat.verticalAlignment"]
    assert len(found) == 1
    rng = found[0]["range"]
    assert (rng["startRowIndex"], rng["startColumnIndex"], rng["endColumnIndex"]) == (ap.DATA_START_ROW, 0, ap.N_COLS)
    assert found[0]["cell"]["userEnteredFormat"]["verticalAlignment"] == "TOP"


def test_horizontal_alignment_columns():
    reqs = ap.data_format_requests(9, 200, [1])
    got = {(x["repeatCell"]["range"]["startColumnIndex"], x["repeatCell"]["range"]["endColumnIndex"]):
           x["repeatCell"]["cell"]["userEnteredFormat"]["horizontalAlignment"]
           for x in reqs if "repeatCell" in x and x["repeatCell"]["fields"] == "userEnteredFormat.horizontalAlignment"}
    assert got == {(1, 3): "LEFT", (8, 10): "CENTER"}


def sku(**o):
    d = {"sku": "s", "offer_id": "o", "price": 100.0, "min_price": 120.0, "stock": 1,
         "days_no_sales": 400, "cost": 50.0, "sold_14d": 0}
    d.update(o)
    return d


def test_dead_stock_and_price_gap_get_consistent_price_action():
    tasks = {t.rule_id: t for t in r.evaluate_sku(sku())}
    assert {"dead_stock", "price_below_min"} <= set(tasks)
    assert "не обязательно" in tasks["price_below_min"].action
    assert "Неликвид" in tasks["price_below_min"].action
    assert tasks["dead_stock"].action == "Распродать (цена возврата денег) или вывести"
    assert tasks["price_below_min"].severity == 2


def test_price_gap_alone_keeps_original_action():
    d = sku(days_no_sales=0)
    tasks = {t.rule_id: t for t in r.evaluate_sku(d)}
    assert "dead_stock" not in tasks
    assert tasks["price_below_min"].action == r.check_price_below_min(d).action
