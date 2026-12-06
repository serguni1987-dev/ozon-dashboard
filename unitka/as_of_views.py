"""Historical previews: compute dated values, never publish to live sheets."""
import logging
from .as_of_context import resolve_as_of, cap_range, last_day_of_month, parse_day

log = logging.getLogger(__name__)
UNDATED = ("cash", "accounts_payable", "tax_paid")


def _preview(kind, ctx, **payload):
    out = {"status": "HISTORICAL_PREVIEW", "kind": kind, "published": False,
           "requested_as_of": ctx["as_of"], "undated_manual_inputs_excluded": list(UNDATED),
           "bank_dates_verified": False, "external_completeness_verified": False}
    out.update(payload)
    log.warning("%s: historical %s computed but NOT published to the live sheet", kind, ctx["as_of"])
    return out


def _require_historical(as_of, today):
    ctx = resolve_as_of(as_of, today)
    if not ctx["historical"]:
        raise ValueError("historical preview requires a date before today")
    return ctx


def _receivables(as_of, build):
    if build is None:
        from .calc_receivables import build
    s = build(as_of[:4] + "-01-01", as_of)[0]
    ok = bool(s.get("balance_available"))
    return {"value": s["receivables"] if ok else None, "available": ok,
            "actual_period": s.get("actual_period"), "fetched_at": s.get("balance_fetched_at"),
            "period_matches_requested": s.get("balance_period_matches_requested"),
            "fetched_before_period_end": s.get("balance_fetched_before_period_end")}


def _stock(cur, as_of, stock):
    if stock is None:
        from .stock_dates import stock_as_of as stock
    v = stock(cur, as_of)
    return {k: v[k] for k in ("actual_stock_date", "status", "value", "known_subtotal",
                              "missing_or_ambiguous_cost_positions", "invalid_quantity_positions")}


def balance_preview(connect, as_of, today=None, receivables_build=None, stock=None):
    ctx = _require_historical(as_of, today)
    conn = connect()
    try:
        inventory = _stock(conn.cursor(), as_of, stock)
    finally:
        conn.close()
    rec = _receivables(as_of, receivables_build)
    known = inventory["value"] + rec["value"] if inventory["value"] is not None and rec["value"] is not None else None
    return _preview("balance", ctx, inventory=inventory, receivables=rec,
                    known_partial_assets=known, total_assets=None, total_liabilities=None, equity=None)


def dashboard_preview(connect, as_of, today=None, receivables_build=None, stock=None, pnl=None):
    ctx = _require_historical(as_of, today)
    if pnl is None:
        from .finance_core import ozon_pnl as pnl
    from .finance_core import month_range, year_range
    d = parse_day(as_of)
    prev_y, prev_m = (d.year - 1, 12) if d.month == 1 else (d.year, d.month - 1)
    ranges = {"as_of_month": cap_range(month_range(d.year, d.month), as_of),
              "previous_month": month_range(prev_y, prev_m),
              "ytd": cap_range(year_range(d.year), as_of)}
    conn = connect()
    try:
        cur = conn.cursor()
        stats = {}
        for name, rng in ranges.items():
            p = pnl(cur, *rng)
            stats[name] = {"from_inclusive": rng[0], "to_exclusive": rng[1], "income": p["income"],
                           "gross_profit": p["gross_profit"], "margin_pct": p["margin_pct"],
                           "cogs_missing": p["cogs_missing"], "cogs_estimated": p["cogs_estimated"]}
        inventory = _stock(cur, as_of, stock)
    finally:
        conn.close()
    return _preview("dashboard", ctx, periods=stats, inventory=inventory,
                    receivables=_receivables(as_of, receivables_build),
                    recommendations=None, rescue_plan=None, tax_burden=None)


def cashflow_preview(sh, as_of, start_balance, get_inflows, get_outflows, today=None):
    ctx = _require_historical(as_of, today)
    d = parse_day(as_of)
    inflows = get_inflows(d.year, as_of=as_of)
    outflows = get_outflows(sh) or {}
    running = start_balance if start_balance is not None else 0.0
    chain = True
    months = []
    for m in range(1, 13):
        if m > d.month:
            months.append({"month": m, "status": "NOT_REACHED"})
            continue
        complete = last_day_of_month(d.year, m) <= d
        inf = inflows.get(m, 0.0)
        out = outflows.get(m)
        row = {"month": m, "status": "COMPLETE" if complete else "PARTIAL", "inflow": inf,
               "outflow": out if complete else None, "net": None, "closing": None}
        if complete and out is not None and chain:
            running += inf - out
            row["net"] = inf - out
            row["closing"] = running
        else:
            chain = False
            if complete and out is not None:
                row["net"] = inf - out
        months.append(row)
    return _preview("cashflow", ctx, year=d.year, opening_balance_known=start_balance is not None,
                    months=months, cash_now_gap="UNAVAILABLE_UNDATED")


def _pnl_ytd(cur, as_of, pnl):
    if pnl is None:
        from .finance_core import ozon_pnl as pnl
    from .finance_core import year_range
    rng = cap_range(year_range(parse_day(as_of).year), as_of)
    p = pnl(cur, *rng)
    out = {"from_inclusive": rng[0], "to_exclusive": rng[1]}
    out.update({k: p[k] for k in ("income", "commission", "services", "ozon_total", "cogs",
                                  "gross_profit", "cogs_missing", "cogs_estimated")})
    return out


def taxes_preview(connect, as_of, today=None, pnl=None):
    ctx = _require_historical(as_of, today)
    conn = connect()
    try:
        ytd = _pnl_ytd(conn.cursor(), as_of, pnl)
    finally:
        conn.close()
    return _preview("taxes", ctx, ytd=ytd, tax_to_pay=None,
                    reason="annual tax settings and payments are undated; not recomputed for a cutoff")


def working_capital_preview(connect, as_of, today=None, pnl=None, stock=None, receivables_build=None):
    ctx = _require_historical(as_of, today)
    conn = connect()
    try:
        cur = conn.cursor()
        ytd = _pnl_ytd(cur, as_of, pnl)
        inventory = _stock(cur, as_of, stock)
    finally:
        conn.close()
    return _preview("working_capital", ctx, ytd=ytd, inventory=inventory,
                    receivables=_receivables(as_of, receivables_build),
                    cash=None, accounts_payable=None, total_capital=None,
                    dio=None, dso=None, dpo=None, ccc=None, roi=None, turnover=None,
                    reason="manual cash and payables are undated; ratios are not published")


def money_in_goods_preview(connect, as_of, today=None, goods=None):
    ctx = _require_historical(as_of, today)
    if goods is None:
        from .stock_dates import goods_as_of as goods
    conn = connect()
    try:
        g = goods(conn.cursor(), as_of)
    finally:
        conn.close()
    keys = ("actual_stock_date", "status", "value", "known_subtotal", "sales_window_start",
            "sales_window_end", "sales_day_divisor", "sales_completeness_verified")
    summary = {k: g.get(k) for k in keys}
    summary["row_count"] = len(g.get("rows") or [])
    return _preview("money_in_goods", ctx, **summary)
