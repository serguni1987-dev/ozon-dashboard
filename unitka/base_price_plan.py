"""План массового обновления базовой цены. Только расчёт, в Ozon ничего не пишет."""
from __future__ import annotations

from . import price_card

MANUAL_GAP = 0.50
DEADBAND = 0.01
RAISE, LOWER, KEEP, MANUAL, SKIP = "raise", "lower", "keep", "manual", "skip"


def _num(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def live_values(items):
    """{артикул: {price, old_price, min_price, commission}} из ответа /v5/product/info/prices."""
    out = {}
    for item in items:
        offer = item.get("offer_id")
        if not offer:
            continue
        price = item.get("price") or {}
        comm = item.get("commissions") or {}
        found = [float(comm[k]) for k in ("sales_percent_fbo", "sales_percent_fbs") if comm.get(k) is not None]
        out[offer] = {"price": _num(price.get("price")), "old_price": _num(price.get("old_price")),
                      "min_price": _num(price.get("min_price")), "commission": max(found) if found else None,
                      "index": str((item.get("price_indexes") or {}).get("color_index") or "")}
    return out


def _row(offer, price, action, note="", **extra):
    row = {"offer_id": offer, "action": action, "price": price, "new_price": None, "change_pct": None,
           "margin_now": None, "margin_new": None, "target_price": None, "note": note,
           "commission": None, "index": "", "break_even": None}
    row.update(extra)
    return row


def plan_row(offer, eco, rec, overhead, live, margin, manual_gap=MANUAL_GAP):
    price = live.get("price") or 0.0
    if eco["cost_unit"] <= 0:
        return _row(offer, price, SKIP, "нет себестоимости")
    if price <= 0:
        return _row(offer, price, SKIP, "нет цены в Ozon")
    comm = live.get("commission")
    if comm is None:
        return _row(offer, price, SKIP, "Ozon не вернул комиссию")
    rec = {**rec, "rates_pct": rec["rates_pct"] - rec["commission_pct"] + comm, "commission_pct": comm}
    card = price_card.sku_card(eco, rec, overhead, price, margin)
    target = card["target_price"]
    extra = {"margin_now": round(card["margin_now"], 1), "target_price": target,
             "commission": comm, "index": live.get("index", ""),
             "break_even": price_card.price_for_margin(eco["cost_unit"], rec["fixed_unit"],
                                                       rec["rates_pct"], overhead, 0.0)}
    if target is None:
        return _row(offer, price, MANUAL, "цену под маржу получить нельзя", **extra)
    gap = target / price - 1
    if gap > manual_gap:
        return _row(offer, price, MANUAL, f"до цены под маржу +{gap * 100:.0f}%", **extra)
    new = card["next_price"]
    change = new / price - 1
    after = price_card.profit_at(new, eco["cost_unit"], rec["fixed_unit"], rec["rates_pct"], overhead)
    extra.update(new_price=new, change_pct=round(change * 100, 1), margin_new=round(after[1], 1))
    if abs(change) < DEADBAND:
        return _row(offer, price, KEEP, "", **extra)
    note = "порог акций выше новой цены" if live.get("min_price", 0) > new else ""
    return _row(offer, price, RAISE if new > price else LOWER, note, **extra)