"""Пульт: фактическая маржа по SKU за период против целевой. Только чтение, пишет CSV в logs."""
from __future__ import annotations

import argparse
import csv
from datetime import date
from pathlib import Path

TARGET_PCT = 10.0
COLUMNS = ["offer_id", "name", "units", "income", "income_per_unit", "commission_pct",
           "logistics_per_unit", "other_pct", "cost_unit", "direct_margin_pct", "margin_pct",
           "target_pct", "gap_pct", "cost_missing"]


def _f(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def build_rows(eco, target=TARGET_PCT):
    rows = []
    for s in (eco.get("skus") or {}).values():
        units, income = _f(s.get("units")), _f(s.get("income"))
        if units <= 0 or income <= 0:
            continue
        margin = _f(s.get("profit")) / income * 100.0
        rows.append({
            "offer_id": s.get("offer_id") or "",
            "name": s.get("name") or "",
            "units": units,
            "income": round(income, 2),
            "income_per_unit": round(income / units, 2),
            "commission_pct": round(_f(s.get("commission")) / income * 100.0, 1),
            "logistics_per_unit": round(_f(s.get("svc_fixed")) / units, 2),
            "other_pct": round(_f(s.get("svc_pct")) / income * 100.0, 1),
            "cost_unit": round(_f(s.get("cost_unit")), 2),
            "direct_margin_pct": round(_f(s.get("direct_profit")) / income * 100.0, 1),
            "margin_pct": round(margin, 1),
            "target_pct": target,
            "gap_pct": round(margin - target, 1),
            "cost_missing": bool(s.get("cost_missing")),
        })
    rows.sort(key=lambda r: r["gap_pct"])
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--target", type=float, default=TARGET_PCT, help="Целевая маржа, %%")
    args = parser.parse_args(argv)
    from . import unit_core
    from .fact_rates import period_bounds
    from .readonly_db import open_readonly

    span = period_bounds(args.days)
    con = open_readonly()
    try:
        eco = unit_core.sku_economics(con.cursor(), span[0], span[1])
    finally:
        con.close()
    rows = build_rows(eco, args.target)
    folder = Path("logs")
    folder.mkdir(exist_ok=True)
    path = folder / f"fact_report_{date.today():%Y%m%d}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    below = [r for r in rows if r["gap_pct"] < 0]
    income = sum(r["income"] for r in rows)
    print(f"Период: {span[0]} .. {span[1]}; SKU с продажами: {len(rows)}; ниже цели {args.target}%: {len(below)}")
    print(f"Выручка: {income:.0f}; файл: {path}")
    solid = [r for r in rows if r["units"] >= 3]
    profit = sum(r["income"] * r["margin_pct"] / 100.0 for r in rows)
    weighted = profit / income * 100.0 if income else 0.0
    print(f"Взвешенная маржа: {weighted:.1f}%; SKU от 3 штук: {len(solid)}, "
          f"из них ниже цели: {sum(1 for r in solid if r['gap_pct'] < 0)}")
    for r in solid[:10]:
        print(f"  {r['offer_id']}: маржа {r['margin_pct']}% (разрыв {r['gap_pct']} п.п.), штук {r['units']:.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
