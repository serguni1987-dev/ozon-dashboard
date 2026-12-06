# -*- coding: utf-8 -*-
"""unitka/today_view.py - карточки «Сегодня»: одна карточка на товар вместо нескольких задач.

group_by_sku() не зависит от Streamlit и базы, поэтому проверяется тестами.
load_snapshot() читает паспорта товаров и правила так же, как calc_action_plan.build_tasks.
"""
from __future__ import annotations

CARD_RULE = "sku"      # ключ статуса карточки в checklist.db вместе с артикулом SKU

TIER = {"negative_margin": 0, "price_below_min": 0, "out_of_stock": 1, "dead_stock": 2}
TITLE = {
    "negative_margin": "Отрицательная маржа",
    "price_below_min": "Цена ниже порога",
    "out_of_stock": "Нет в наличии",
    "dead_stock": "Неликвид",
}
KIND = {
    "negative_margin": "убыток за 30 дней",
    "price_below_min": "ценовой разрыв на остатке, не денежный убыток",
    "out_of_stock": "упущенная выручка, оценка",
    "dead_stock": "капитал в товаре, не убыток",
}


def group_by_sku(tasks: list[dict], passports: dict) -> list[dict]:
    cards: dict[str, dict] = {}
    for t in tasks:
        card = cards.setdefault(t["sku"], {"sku": t["sku"], "offer_id": t.get("offer_id") or t["sku"], "tasks": []})
        card["tasks"].append(t)
    out = []
    for sku, card in cards.items():
        card["tasks"].sort(key=lambda t: (TIER.get(t["rule_id"], 3), -t["effect"]))
        rule_ids = {t["rule_id"] for t in card["tasks"]}
        card["tier"] = min(TIER.get(r, 3) for r in rule_ids)
        card["top_effect"] = max(t["effect"] for t in card["tasks"])
        card["passport"] = passports.get(sku, {})
        notes = []
        if {"dead_stock", "price_below_min"} <= rule_ids:
            notes.append("Неликвид: сначала решите, распродавать ли товар ниже порога; "
                         "повышать цену до порога не обязательно.")
        if {"out_of_stock", "negative_margin"} <= rule_ids:
            notes.append("Не пополнять, пока не исправлена экономика товара.")
        card["notes"] = notes
        out.append(card)
    out.sort(key=lambda c: (c["tier"], -c["top_effect"], c["offer_id"]))
    return out


def load_snapshot(cur):
    """Паспорта товаров и задачи по правилам (только чтение). Возвращает (tasks, passports)."""
    from . import rules
    from .calc_action_plan import collect_sku_data
    rules.set_thresholds(None)
    passports = collect_sku_data(cur)
    tasks = []
    for p in passports:
        for t in rules.evaluate_sku(p):
            tasks.append({"rule_id": t.rule_id, "sku": str(t.sku), "offer_id": t.offer_id or "",
                          "problem": t.problem, "action": t.action, "effect": float(t.money_impact)})
    keep = ("stock", "price", "min_price", "sold_14d", "days_no_sales", "cost")
    by_sku = {str(p["sku"]): {k: p.get(k) for k in keep} for p in passports}
    return tasks, by_sku
