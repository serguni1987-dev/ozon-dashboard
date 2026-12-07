from collections import namedtuple

from unitka import calc_action_plan as ap

T = namedtuple("T", "rule_id sku severity money_impact")


def order(tasks):
    return [(t.sku, t.rule_id) for t in ap.order_tasks(tasks)]


def test_important_kinds_do_not_mix_by_amount():
    got = order([T("dead_stock", "A", 2, 6284), T("out_of_stock", "B", 2, 2485),
                 T("price_below_min", "C", 2, 100), T("price_below_min", "D", 2, 50)])
    assert [s for s, _ in got] == ["B", "C", "D", "A"]


def test_same_sku_stays_together_price_before_dead_stock():
    got = order([T("price_below_min", "X", 2, 562), T("dead_stock", "X", 2, 3270),
                 T("dead_stock", "Y", 2, 6284), T("out_of_stock", "Z", 2, 2485)])
    assert got == [("Z", "out_of_stock"), ("X", "price_below_min"), ("X", "dead_stock"), ("Y", "dead_stock")]


def test_red_group_first_with_its_own_followup():
    got = order([T("out_of_stock", "Q", 2, 9999), T("negative_margin", "R", 1, 624),
                 T("out_of_stock", "R", 2, 3392)])
    assert got == [("R", "negative_margin"), ("R", "out_of_stock"), ("Q", "out_of_stock")]


def test_red_kinds_keep_amount_order():
    got = order([T("negative_margin", "N", 1, 624), T("price_below_min", "P", 1, 2177)])
    assert got == [("P", "price_below_min"), ("N", "negative_margin")]


def test_order_is_stable_for_equal_amounts():
    got = order([T("dead_stock", "b", 2, 100), T("dead_stock", "a", 2, 100)])
    assert [s for s, _ in got] == ["a", "b"]
