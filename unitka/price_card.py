"""Базовая цена: цена под заданную маржу и карточка SKU. Только расчёт, в Ozon ничего не пишет."""
from __future__ import annotations

import math

from . import settings
from .unit_core import price_floor

LABELS = ("маржа базовой цены", "маржа базовая")
MAX_STEP = 0.15


def base_margin(sh=None, grid=None):
    """Маржа базовой цены, % из листа НАСТРОЙКИ; нет строки или значение вне 0..90 — None."""
    if sh is None and grid is None:
        return None
    grid = settings.read_grid(sh) if grid is None else grid
    value = settings.to_float(settings._param(settings._params(grid), *LABELS))
    return value if value is not None and 0 <= value < 90 else None


def price_for_margin(cost_unit, fixed_unit, rates_pct, overhead_pct, margin_pct):
    """Цена, при которой маржа с учётом общих расходов равна margin_pct; None — недостижимо."""
    raw = price_floor(cost_unit, fixed_unit, rates_pct + overhead_pct + margin_pct)
    return None if raw is None else float(math.ceil(round(raw, 2)))


def profit_at(price, cost_unit, fixed_unit, rates_pct, overhead_pct):
    """(прибыль на штуку, маржа %) при цене price; None, если цены нет."""
    if not price or price <= 0:
        return None
    profit = price * (1 - (rates_pct + overhead_pct) / 100.0) - fixed_unit - cost_unit
    return profit, profit / price * 100.0


def step_limited(current, target, max_step=MAX_STEP):
    """Цель, ограниченная шагом ±max_step от текущей цены, в целых рублях."""
    low, high = current * (1 - max_step), current * (1 + max_step)
    value = min(max(target, low), high)
    return float(math.ceil(round(value, 2))) if value >= current else float(math.floor(round(value, 2)))


def sku_card(eco_sku, floor_rec, overhead_pct, price, margin_pct):
    """Данные карточки SKU: прибыль и маржа сейчас, цена под маржу, цена с учётом шага."""
    cost, fixed, rates = eco_sku["cost_unit"], floor_rec["fixed_unit"], floor_rec["rates_pct"]
    now = profit_at(price, cost, fixed, rates, overhead_pct)
    target = price_for_margin(cost, fixed, rates, overhead_pct, margin_pct) if cost > 0 else None
    return {
        "offer_id": eco_sku.get("offer_id", ""), "price": price, "cost": cost,
        "commission_pct": floor_rec["commission_pct"], "fixed_unit": fixed,
        "profit_unit": now[0] if now else None, "margin_now": now[1] if now else None,
        "target_margin": margin_pct, "target_price": target,
        "next_price": step_limited(price, target) if target and price else None,
    }