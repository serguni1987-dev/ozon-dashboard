# -*- coding: utf-8 -*-
"""unitka/today_view.py - карточки «Сегодня»: одна карточка на товар вместо нескольких задач.

group_by_sku() не зависит от Streamlit и базы, поэтому проверяется тестами.
load_snapshot() читает паспорта товаров и правила так же, как calc_action_plan.build_tasks.
"""
from __future__ import annotations

CARD_RULE = "sku"      # ключ статуса карточки в checklist.db вместе с артикулом SKU

TIER = {"negative_margin": 0, "price_below_min": 0, "price_below_full": 1, "out_of_stock": 1, "dead_stock": 2}
TITLE = {
    "negative_margin": "Отрицательная маржа",
    "price_below_min": "Цена ниже порога",
    "price_below_full": "Цена не покрывает общие расходы",
    "out_of_stock": "Нет в наличии",
    "dead_stock": "Неликвид",
}
PRICE_IDLE_TIER = 1.5   # цена ниже порога без продаж за 14 дней: между «нет в наличии» и «неликвид»


def _rule_tier(rule_id: str, passport: dict) -> float:
    if rule_id == "price_below_min":
        sold = (passport or {}).get("sold_14d")
        try:
            if sold is not None and sold != "" and float(sold) == 0:
                return PRICE_IDLE_TIER
        except (TypeError, ValueError):
            pass
    return TIER.get(rule_id, 3)


KIND = {
    "negative_margin": "убыток за 30 дней",
    "price_below_min": "ценовой разрыв на остатке, не денежный убыток",
    "price_below_full": "разрыв до общих расходов на остатке, не убыток",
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
        passport = passports.get(sku, {})
        card["tasks"].sort(key=lambda t: (_rule_tier(t["rule_id"], passport), -t["effect"]))
        rule_ids = {t["rule_id"] for t in card["tasks"]}
        card["tier"] = min(_rule_tier(r, passport) for r in rule_ids)
        card["top_effect"] = max(t["effect"] for t in card["tasks"])
        # для порядка карточек берём сумму только из задач ведущего вида: разные виды не смешиваем
        card["sort_effect"] = max(t["effect"] for t in card["tasks"]
                                  if _rule_tier(t["rule_id"], passport) == card["tier"])
        card["passport"] = passport
        notes = []
        if {"dead_stock", "price_below_min"} <= rule_ids:
            notes.append("Неликвид: сначала решите, распродавать ли товар ниже порога; "
                         "повышать цену до порога не обязательно.")
        if {"out_of_stock", "negative_margin"} <= rule_ids:
            notes.append("Не пополнять, пока не исправлена экономика товара.")
        card["notes"] = notes
        out.append(card)
    out.sort(key=lambda c: (c["tier"], -c["sort_effect"], c["offer_id"]))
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
