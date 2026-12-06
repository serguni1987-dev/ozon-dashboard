# -*- coding: utf-8 -*-
from unitka.today_view import group_by_sku


def task(rule, sku, effect, offer="A"):
    return {"rule_id": rule, "sku": sku, "offer_id": offer, "problem": "p", "action": "a", "effect": effect}


def test_one_card_per_sku_with_all_reasons():
    cards = group_by_sku([task("price_below_min", "1", 134), task("dead_stock", "1", 2421),
                          task("price_below_min", "2", 10)], {})
    assert len(cards) == 2
    one = next(c for c in cards if c["sku"] == "1")
    assert [t["rule_id"] for t in one["tasks"]] == ["price_below_min", "dead_stock"]


def test_dead_stock_with_price_gap_gets_note():
    card = group_by_sku([task("price_below_min", "1", 1), task("dead_stock", "1", 2)], {})[0]
    assert any("Неликвид" in n for n in card["notes"])


def test_out_of_stock_with_negative_margin_says_do_not_restock():
    card = group_by_sku([task("negative_margin", "1", 624), task("out_of_stock", "1", 3392)], {})[0]
    assert any("Не пополнять" in n for n in card["notes"])
    assert card["tasks"][0]["rule_id"] == "negative_margin"


def test_cards_sorted_by_tier_then_effect():
    cards = group_by_sku([task("dead_stock", "d", 9999, "D"), task("out_of_stock", "o", 5000, "O"),
                          task("price_below_min", "p", 10, "P"), task("negative_margin", "n", 600, "N")], {})
    assert [c["offer_id"] for c in cards] == ["N", "P", "O", "D"]


def test_passport_attached_and_missing_is_empty():
    cards = group_by_sku([task("out_of_stock", "1", 1), task("out_of_stock", "2", 2)], {"1": {"stock": 0}})
    assert {c["sku"]: c["passport"] for c in cards} == {"1": {"stock": 0}, "2": {}}
