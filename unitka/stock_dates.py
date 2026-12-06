"""Dated stock views: SELECT-only, no loaders, settings or publishers."""
from datetime import date, timedelta
import math


def parse_day(value):
    if not isinstance(value, str):
        raise ValueError("Expected YYYY-MM-DD")
    d = date.fromisoformat(value)
    if d.isoformat() != value:
        raise ValueError("Expected canonical YYYY-MM-DD")
    return d


def _number(value):
    try:
        n = float(value) if value is not None and not isinstance(value, bool) else None
    except (ValueError, TypeError, OverflowError):
        return None
    return n if n is not None and math.isfinite(n) else None


def stock_as_of(cur, as_of):
    """Value the last recorded stock <= as_of at costs effective by that stock day.

    Missing stock/cost is unknown, not zero. This does not certify API completeness.
    """
    parse_day(as_of)
    cur.execute("SELECT MAX(date) FROM stock_daily WHERE date <= ?", (as_of,))
    actual = cur.fetchone()[0]
    result = dict(requested_as_of=as_of, actual_stock_date=actual,
                  valuation_date=actual, value=None, known_subtotal=0.0,
                  missing_or_ambiguous_cost_positions=0, invalid_quantity_positions=0,
                  status="NO_STOCK_SNAPSHOT", positions=[],
                  external_completeness_verified=False)
    if actual is None:
        return result
    parse_day(actual)
    cur.execute("SELECT sku, date_from, cost_price FROM product_cost_history "
                "WHERE substr(date_from,1,10) <= ? ORDER BY date_from", (actual,))
    costs = {}
    for sku, effective, value in cur.fetchall():
        key = str(sku) if sku is not None else None
        if key not in costs or effective > costs[key][0]:
            costs[key] = (effective, [_number(value)])
        elif effective == costs[key][0]:
            costs[key][1].append(_number(value))
    cur.execute("SELECT sku, fbo_present, fbs_present FROM stock_daily WHERE date = ?", (actual,))
    for sku, fbo, fbs in cur.fetchall():
        a, b = _number(fbo), _number(fbs)
        valid = a is not None and b is not None and a >= 0 and b >= 0 and sku is not None
        qty = a + b if valid else None
        if qty is not None and not math.isfinite(qty):
            qty = None
        if qty == 0:
            continue
        cost_record = costs.get(str(sku))
        price = cost_record[1][0] if cost_record and len(cost_record[1]) == 1 else None
        if price is not None and price < 0:
            price = None
        value = qty * price if qty is not None and price is not None else None
        if value is not None and not math.isfinite(value):
            value = None
        if qty is None:
            result["invalid_quantity_positions"] += 1
        if price is None or (qty is not None and value is None):
            result["missing_or_ambiguous_cost_positions"] += 1
        if value is not None:
            result["known_subtotal"] += value
        result["positions"].append(dict(sku=sku, qty=qty, cost=price, stock_value=value))
    incomplete = result["invalid_quantity_positions"] or result["missing_or_ambiguous_cost_positions"]
    if not math.isfinite(result["known_subtotal"]):
        incomplete = True
        result["known_subtotal"] = None
    result["status"] = "INCOMPLETE_VALUATION" if incomplete else ("AS_REQUESTED" if actual == as_of else "OLDER_SNAPSHOT")
    result["value"] = None if incomplete else result["known_subtotal"]
    return result


def goods_as_of(cur, as_of):
    """Stock and recorded sales, with no sales after the selected stock day.

    Preserve the legacy inclusive lower bound (stock day minus 30 days) and
    divisor 30; the range is explicitly exposed rather than silently redefined.
    """
    view = stock_as_of(cur, as_of)
    result = {k:v for k,v in view.items() if k != "positions"}
    result.update(rows=[], sales_window_start=None, sales_window_end=view["actual_stock_date"],
                  sales_day_divisor=30, sales_completeness_verified=False)
    if view["actual_stock_date"] is None:
        return result
    end = parse_day(view["actual_stock_date"])
    try:
        start = (end - timedelta(days=30)).isoformat()
    except OverflowError as exc:
        raise ValueError("Stock day is too early for a 30-day lookback") from exc
    result["sales_window_start"] = start
    cur.execute("SELECT sku, SUM(quantity), SUM(CASE WHEN quantity IS NULL OR quantity < 0 THEN 1 ELSE 0 END) "
                "FROM realization_daily WHERE substr(date,1,10) >= ? AND substr(date,1,10) <= ? "
                "AND is_return = 0 GROUP BY sku", (start, end.isoformat()))
    sales = {str(sku): (None if bad else _number(n)) for sku, n, bad in cur.fetchall()}
    for position in view["positions"]:
        r = dict(position)
        sold = sales.get(str(r["sku"]), 0.0)
        days = r["qty"] / (sold / 30.0) if sold is not None and sold > 0 and r["qty"] is not None else None
        if days is not None and not math.isfinite(days):
            days = None
        r.update(sold_30d=sold, days=days,
                 status="NO_RECORDED_SALES" if sold == 0 else "RECORDED_SALES_ESTIMATE" if days is not None else "UNKNOWN_SALES_OR_QUANTITY")
        result["rows"].append(r)
    result["rows"].sort(key=lambda r:(r["stock_value"] is not None, r["stock_value"] or 0), reverse=True)
    return result
