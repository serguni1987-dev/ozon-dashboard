"""Синхронизация costs_all.csv -> product_cost_history (нормализованные даты, новые цены)."""
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

from .cost_import import CostCsvError, apply_changes, parse_cost_csv, plan_changes


def load_costs(csv_path=None, db_path=None, dry_run=False):
    if csv_path is None or db_path is None:
        from . import config
        csv_path = csv_path or config.COSTS_CSV
        db_path = db_path or config.DB_PATH
    csv_path, db_path = Path(csv_path), Path(db_path)
    if not csv_path.exists():
        print(f"[!] CSV не найден: {csv_path}")
        return 0
    try:
        parsed = parse_cost_csv(csv_path.read_text(encoding="utf-8-sig"))
    except CostCsvError as exc:
        print(f"[!] CSV не загружен: {exc}")
        return 0
    target = db_path.resolve().as_uri() + "?mode=ro" if dry_run else str(db_path)
    con = sqlite3.connect(target, uri=dry_run)
    try:
        plan = plan_changes(con.cursor(), parsed["records"])
        if not dry_run:
            apply_changes(con, plan, datetime.now().isoformat(timespec="seconds"))
            con.commit()
    finally:
        con.close()
    reasons = Counter(i["code"] for i in parsed["issues"])
    mode = "ПРОБНЫЙ ЗАПУСК" if dry_run else "OK"
    print(f"[{mode}] load_costs: добавлено={len(plan['inserts'])}, обновлено={len(plan['updates'])}, "
          f"без изменений={plan['same']}, замечания={dict(reasons)}")
    if plan["existing_non_iso_rows"]:
        print(f"[!] В базе {plan['existing_non_iso_rows']} строк с датой не в формате YYYY-MM-DD")
    return len(plan["inserts"]) + len(plan["updates"])


if __name__ == "__main__":
    import sys
    load_costs(dry_run="--dry-run" in sys.argv)
