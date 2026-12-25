"""Пульт: сохранённые сценарии плановой юнит-экономики. Только расчёт и JSON-файл."""
from __future__ import annotations

import json
from pathlib import Path


def scenarios_path(plan_path):
    return Path(plan_path).with_name("unit_plan_scenarios.json")


def load_scenarios(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def save_scenarios(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def compare_rows(scenarios, calc):
    """scenarios: {название: план}; calc - функция плана, например plan_calc."""
    rows = []
    for name, plan in scenarios.items():
        res = calc(plan)
        be = res.get("break_even_units")
        rows.append({
            "Сценарий": name,
            "Продажи, шт./мес": round(float(plan.get("units") or 0), 1),
            "Цена, ₽": round(float(plan.get("price") or 0)),
            "Выручка, ₽/мес": round(res["revenue"]),
            "Прибыль, ₽/мес": round(res["profit"]),
            "Маржа, %": round(res["margin_pct"], 1),
            "Безубыточность, шт.": round(be) if be else None,
        })
    return rows
