# -*- coding: utf-8 -*-
from types import SimpleNamespace as NS

from unitka import calc_action_plan as c


def T(rule, sku, sev, money, offer=None):
    return NS(rule_id=rule, sku=sku, offer_id=offer or sku, severity=sev, money_impact=money,
              problem="p-" + rule, action="a")


def test_rows_of_one_sku_are_adjacent_and_critical_first():
    tasks = [T("out_of_stock", "A", 2, 4476), T("price_below_min", "B", 1, 2177),
             T("negative_margin", "C", 1, 624), T("out_of_stock", "C", 2, 3392),
             T("dead_stock", "A", 2, 100)]
    got = [(t.sku, t.rule_id) for t in c.order_tasks(tasks)]
    assert got == [("B", "price_below_min"), ("C", "negative_margin"), ("C", "out_of_stock"),
                   ("A", "out_of_stock"), ("A", "dead_stock")]


def test_order_does_not_lose_or_change_tasks():
    tasks = [T("dead_stock", str(i), 2, i) for i in range(20)]
    assert sorted(t.sku for t in c.order_tasks(tasks)) == sorted(t.sku for t in tasks)


def test_task_row_has_fixed_width_and_keeps_status_columns():
    row = c.task_row(T("price_below_min", "1", 1, 2177.4, "LR629"), "🔧 В работе", {"stock": 1, "sold_14d": 0})
    assert len(row) == c.N_COLS == len(c.HEADER)
    assert row[2] == "1" and row[6] == "🔧 В работе" and row[7] == "price_below_min"   # старые колонки C, G, H
    assert row[8] == 1 and row[9] == 0 and "не убыток" in row[10]


def test_task_row_without_passport_leaves_blanks():
    row = c.task_row(T("dead_stock", "1", 2, 5), c.STATUS_NEW)
    assert row[8] == "" and row[9] == ""


def test_old_columns_positions_unchanged_for_status_reader():
    assert c.HEADER[:8] == ["Срочность", "Артикул", "SKU", "Проблема", "Что делать", "Эффект, ₽", "Статус", "rule_id"]


def test_format_requests_clear_old_rows_and_set_dropdown():
    reqs = c.data_format_requests(9, 200, [1, 2, 2])
    clear = reqs[0]["repeatCell"]
    assert clear["range"]["startRowIndex"] == c.DATA_START_ROW and clear["range"]["endRowIndex"] == 200
    dropdown = [r for r in reqs if "setDataValidation" in r and "rule" in r["setDataValidation"]][0]["setDataValidation"]
    assert dropdown["range"]["startColumnIndex"] == 6 and dropdown["range"]["endRowIndex"] == c.DATA_START_ROW + 3
    assert [v["userEnteredValue"] for v in dropdown["rule"]["condition"]["values"]] == c.STATUS_CHOICES
    assert dropdown["rule"]["strict"] is False
    assert not any("deleteSheet" in r or "deleteDimension" in r for r in reqs)


def test_status_choices_contain_default_new():
    assert c.STATUS_NEW in c.STATUS_CHOICES


def test_build_tasks_wrapper_returns_tasks_only(monkeypatch):
    sentinel = ([T("dead_stock", "1", 2, 1)], {"1": {}})
    monkeypatch.setattr(c, "build_tasks_and_passports", lambda *a, **k: sentinel)
    assert c.build_tasks(None) == sentinel[0]
