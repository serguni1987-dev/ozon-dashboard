"""Пульт: факт по каждому SKU за период для уточнения плановой юнит-экономики. Только чтение."""
from __future__ import annotations

from datetime import date, timedelta

PERIOD_DAYS = 90
MIN_UNITS = 3


def period_bounds(days: int = PERIOD_DAYS, today: date | None = None):
    """[с, по): начало сдвинуто на 1-е число месяца, конец завтра.

    Закрытые месяцы в sku_economics берутся целиком из отчёта о реализации, поэтому начало периода
    должно совпадать с началом месяца, иначе штуки и услуги окажутся из разных периодов.
    """
    now = today or date.today()
    start = (now - timedelta(days=days)).replace(day=1)
    return start.isoformat(), (now + timedelta(days=1)).isoformat()


def own_rates(eco: dict, min_units: float = MIN_UNITS) -> dict:
    """{offer_id: {logistics, other_pct, units, basis}} для SKU с продажами >= min_units за период.

    logistics  - фиксированные услуги Ozon по SKU (логистика, отмены, возвраты, штрафы со SKU) на чистую штуку.
    other_pct  - процентные услуги по SKU (эквайринг, Stars, бренд-комиссия) в % от дохода SKU.
    SKU без offer_id, с малыми продажами, без дохода или без логистики не попадают: для них остаётся план.
    """
    out = {}
    for _sku, s in (eco.get("skus") or {}).items():
        offer = str(s.get("offer_id") or "").strip()
        units, income = float(s.get("units") or 0.0), float(s.get("income") or 0.0)
        logistics = max(0.0, float(s.get("svc_fixed") or 0.0)) / units if units > 0 else 0.0
        if not offer or units < min_units or income <= 0 or logistics <= 0:
            continue
        out[offer] = {
            "logistics": logistics,
            "other_pct": max(0.0, float(s.get("svc_pct") or 0.0)) / income * 100.0,
            "units": units,
            "basis": "факт",
        }
    return out


def load_own(days: int = PERIOD_DAYS, min_units: float = MIN_UNITS, today: date | None = None):
    """Факт по SKU из базы Пульта: (own_rates, (с, по))."""
    from . import unit_core
    from .readonly_db import open_readonly

    span = period_bounds(days, today)
    conn = open_readonly()
    try:
        eco = unit_core.sku_economics(conn.cursor(), span[0], span[1])
    finally:
        conn.close()
    return own_rates(eco, min_units), span
