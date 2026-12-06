"""Read-only check: sold quantity whose cost is missing or not positive."""


def cost_gaps(cur, date_from, date_to, iter_products=None, sku_key=None, month_bounds=None, cost_latest=None):
    if iter_products is None or sku_key is None:
        from .accrual_detail import iter_accrual_products, sku_key as default_key
        iter_products = iter_products or iter_accrual_products
        sku_key = sku_key or default_key
    if month_bounds is None or cost_latest is None:
        from .finance_core import _COST_LATEST, _month_bounds
        month_bounds = month_bounds or _month_bounds
        cost_latest = cost_latest or _COST_LATEST
    cur.execute("SELECT DISTINCT month FROM monthly_realization_rows")
    available = {r[0] for r in cur.fetchall()}
    closed, monthly = set(), {}
    for month, _start, _end in month_bounds(date_from, date_to):
        if month not in available:
            continue
        closed.add(month)
        cur.execute(
            "SELECT m.sku, COALESCE(json_extract(m.raw_json, '$.delivery_commission.quantity'), m.quantity, 0)"
            " - COALESCE(json_extract(m.raw_json, '$.return_commission.quantity'), 0), c.cost_price"
            " FROM monthly_realization_rows m LEFT JOIN (" + cost_latest + ") c ON m.sku = c.sku WHERE m.month = ?", (month,))
        for sku, qty, cost in cur.fetchall():
            if (cost is None or float(cost) <= 0) and qty:
                monthly[str(sku)] = monthly.get(str(sku), 0.0) + float(qty)
    cur.execute(cost_latest)
    costs = {sku_key(sku): float(cost or 0) for sku, cost in cur.fetchall()}
    daily = {}
    for row in iter_products(cur, date_from, date_to):
        if row["date"][:7] in closed or row["accrued_category"] != "POSTING":
            continue
        sign = 1 if row["sale_price"] > 0 else -1 if row["sale_price"] < 0 else 0
        qty = sign * row["quantity"]
        if qty and costs.get(row["sku"], 0.0) <= 0:
            daily[str(row["sku"])] = daily.get(str(row["sku"]), 0.0) + qty
    monthly = {k: v for k, v in monthly.items() if abs(v) > 1e-9}
    daily = {k: v for k, v in daily.items() if abs(v) > 1e-9}
    return {"has_gap": bool(monthly or daily), "gap_sku_count": len(set(monthly) | set(daily)),
            "monthly_closed_gap": monthly, "daily_open_gap": daily, "closed_months": sorted(closed)}
