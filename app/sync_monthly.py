# -*- coding: utf-8 -*-
"""
sync_monthly.py - отчёт о реализации Ozon за месяц (новая схема Seller API).

Цепочка: /v1/report/finance/realization/list -> .../number/create -> /v1/report/info -> CSV.
Старый метод /v2/finance/realization (отключается 17.01.2027) больше не используется.

    py sync_monthly.py                    предыдущий месяц
    py sync_monthly.py --month 2026-10    конкретный месяц
    py sync_monthly.py --month 2026-10 --dry-run   только сверка с базой, без записи
    py sync_monthly.py --month 2026-10 --force     перезаписать уже загруженный месяц

Если отчёта за месяц в списке Ozon ещё нет, скрипт завершается с текстом
"Monthly report is empty; availability requires review" - его ждёт daily_update.ps1 (статус WAIT).
Любая другая проблема - обычная ошибка (FAIL).
"""
import argparse
import calendar
import csv
import io
import json
import math
import os
import sqlite3
import time
from datetime import date, datetime

import requests
from dateutil.relativedelta import relativedelta
from dotenv import load_dotenv

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(APP_DIR, ".env")
DB = os.path.join(APP_DIR, "ozon.db")
OUT_DIR = os.path.join(os.path.dirname(APP_DIR), "out")

load_dotenv(ENV_PATH)

BASE = "https://api-seller.ozon.ru"
TAX_RATE = 0.15
POLL_SECONDS = 5
POLL_LIMIT_SECONDS = 240
WAIT_MARK = "Monthly report is empty; availability requires review"

REQUIRED_COLUMNS = (
    "row_number", "commission_ratio", "seller_price_per_instance",
    "item_sku", "item_barcode", "item_name", "item_offer_id",
    "delivery_commission_amount", "delivery_commission_bonus", "delivery_commission_standard_fee",
    "delivery_commission_total", "delivery_commission_quantity", "delivery_commission_stars",
    "delivery_commission_bank_coinvestment", "delivery_commission_pick_up_point_coinvestment",
    "return_commission_amount", "return_commission_bonus", "return_commission_standard_fee",
    "return_commission_total", "return_commission_quantity", "return_commission_stars",
    "return_commission_bank_coinvestment", "return_commission_pick_up_point_coinvestment",
)
RETURN_COLUMNS = tuple(c for c in REQUIRED_COLUMNS if c.startswith("return_commission_"))

DDL = """
CREATE TABLE IF NOT EXISTS monthly_reports (
    month TEXT PRIMARY KEY, year INTEGER, month_num INTEGER, report_number TEXT, report_date TEXT,
    period_start TEXT, period_end TEXT,
    seller_price_sum REAL DEFAULT 0, sale_price_sum REAL DEFAULT 0, gross_commission_sum REAL DEFAULT 0,
    bonus_sum REAL DEFAULT 0, coinvestment_sum REAL DEFAULT 0, logistics_sum REAL DEFAULT 0,
    total_held_sum REAL DEFAULT 0, effective_fee_sum REAL DEFAULT 0, stars_sum REAL DEFAULT 0,
    tax_base REAL DEFAULT 0, tax_15 REAL DEFAULT 0, net_profit REAL DEFAULT 0,
    fetched_at TEXT, raw_json TEXT
);
CREATE TABLE IF NOT EXISTS monthly_realization_rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT, month TEXT NOT NULL, row_number INTEGER, sku INTEGER,
    offer_id TEXT, barcode TEXT, item_name TEXT, seller_price REAL, sale_price REAL, quantity INTEGER,
    commission_ratio REAL, gross_commission REAL, bonus REAL, coinvestment REAL, logistics REAL,
    total_held REAL, effective_fee REAL, stars REAL, is_return INTEGER DEFAULT 0, raw_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_mrr_month ON monthly_realization_rows(month);
CREATE INDEX IF NOT EXISTS idx_mrr_sku ON monthly_realization_rows(sku);
"""


def init_tables(con):
    con.executescript(DDL)
    con.commit()


def to_float(value):
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise ValueError("Boolean monthly amount")
    text = str(value).strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
    if text == "":
        return 0.0
    amount = float(text)
    if not math.isfinite(amount):
        raise ValueError("Non-finite monthly amount")
    return amount


def to_int(value):
    number = to_float(value)
    if number != int(number):
        raise ValueError("Non-integer quantity: %r" % (value,))
    return int(number)


def norm_date(text):
    """'2026-11-1' -> date(2026, 11, 1)."""
    year, month, day = (int(p) for p in str(text).strip().split("-"))
    return date(year, month, day)


def iso(text):
    return norm_date(text).isoformat() if text else ""


# ---------------------------------------------------------------- Ozon API

def _headers():
    client_id, api_key = os.getenv("OZON_CLIENT_ID"), os.getenv("OZON_API_KEY")
    if not client_id or not api_key:
        raise RuntimeError("OZON_CLIENT_ID / OZON_API_KEY не заданы в app/.env")
    return {"Client-Id": client_id, "Api-Key": api_key, "Content-Type": "application/json"}


def api_post(path, body, timeout=60):
    resp = requests.post(BASE + path, headers=_headers(), json=body, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError("Ozon API %s: HTTP %s %s" % (path, resp.status_code, resp.text[:300]))
    data = resp.json()
    if not isinstance(data, dict):
        raise RuntimeError("Ozon API %s: unexpected response" % path)
    return data


def find_report_number(year, month):
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    data = api_post("/v1/report/finance/realization/list",
                    {"from": first.isoformat(), "to": last.isoformat()})
    reports = data.get("reports")
    if not isinstance(reports, list):
        raise RuntimeError("Ozon list: field 'reports' is missing")
    exact = [r for r in reports if norm_date(r["from"]) == first and norm_date(r["to"]) == last]
    if len(exact) > 1:
        raise RuntimeError("Several Ozon reports for %04d-%02d: %s; manual review required"
                           % (year, month, ", ".join(str(r.get("number")) for r in exact)))
    if exact:
        return str(exact[0]["number"])
    if reports:
        raise RuntimeError("Ozon returned reports with other periods: %s; manual review required"
                           % "; ".join("%s %s..%s" % (r.get("number"), r.get("from"), r.get("to")) for r in reports))
    raise RuntimeError(WAIT_MARK + " (в списке Ozon нет отчёта за этот месяц)")


def request_report(number):
    created = api_post("/v1/report/finance/realization/number/create", {"number": str(number)})
    code = created.get("code")
    if not code:
        raise RuntimeError("Ozon number/create: no report code in response")
    deadline = time.monotonic() + POLL_LIMIT_SECONDS
    while True:
        info = api_post("/v1/report/info", {"code": code}).get("result") or {}
        status = info.get("status")
        if status == "success" and info.get("file"):
            extra = {str(i.get("key")): i.get("value") for i in info.get("additional_data") or []}
            return info["file"], extra
        if status not in ("processing", "waiting", "in_progress", None, ""):
            raise RuntimeError("Ozon report %s: status=%s error=%s" % (code, status, info.get("error")))
        if time.monotonic() > deadline:
            raise RuntimeError("Ozon report %s: not ready after %s s" % (code, POLL_LIMIT_SECONDS))
        time.sleep(POLL_SECONDS)


def download_csv(url):
    resp = requests.get(url, timeout=120)  # ссылка подписана, ключи Ozon сюда не отправляем
    if resp.status_code != 200:
        raise RuntimeError("Report file download: HTTP %s" % resp.status_code)
    return resp.content.decode("utf-8-sig")


def fetch_report(year, month):
    number = find_report_number(year, month)
    url, extra = request_report(number)
    text = download_csv(url)
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "realization_%s.csv" % number), "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(text)
    return number, extra, text


# ---------------------------------------------------------------- разбор и суммы

def parse_rows(text):
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise RuntimeError("Report CSV: missing columns: %s" % ", ".join(missing))
    rows = list(reader)
    if not rows:
        raise RuntimeError("Monthly report file has no rows; manual review required")
    return rows


def calc_row(row):
    seller_price = to_float(row["seller_price_per_instance"])
    dc_qty = to_int(row["delivery_commission_quantity"])
    dc_amount = to_float(row["delivery_commission_amount"])
    dc_bonus = to_float(row["delivery_commission_bonus"])
    dc_std_fee = to_float(row["delivery_commission_standard_fee"])
    dc_total = to_float(row["delivery_commission_total"])
    dc_ci = to_float(row["delivery_commission_bank_coinvestment"]) + to_float(row["delivery_commission_pick_up_point_coinvestment"])
    dc_stars = to_float(row["delivery_commission_stars"])
    rc_amount = to_float(row["return_commission_amount"])
    rc_bonus = to_float(row["return_commission_bonus"])
    rc_std_fee = to_float(row["return_commission_standard_fee"])
    rc_total = to_float(row["return_commission_total"])
    rc_ci = to_float(row["return_commission_bank_coinvestment"]) + to_float(row["return_commission_pick_up_point_coinvestment"])
    rc_stars = to_float(row["return_commission_stars"])
    is_return = 1 if any(to_float(row[c]) != 0 for c in RETURN_COLUMNS) else 0

    total_held = dc_total - rc_total
    total_gross_fee = dc_std_fee - rc_std_fee
    total_bonus = dc_bonus - rc_bonus
    total_coinv = dc_ci - rc_ci
    return {
        "seller_price": seller_price * dc_qty,
        "sale_price": dc_amount - rc_amount,
        "quantity": dc_qty,
        "gross_commission": total_gross_fee,
        "bonus": total_bonus,
        "coinvestment": total_coinv,
        "logistics": total_held - total_gross_fee,
        "total_held": total_held,
        "effective_fee": total_held - total_bonus - total_coinv,
        "stars": dc_stars - rc_stars,
        "is_return": is_return,
    }


SUM_KEYS = ("seller_price", "sale_price", "gross_commission", "bonus", "coinvestment",
            "logistics", "total_held", "effective_fee", "stars")


def totals(calculated):
    sums = {k: sum(c[k] for c in calculated) for k in SUM_KEYS}
    sums["tax_base"] = sums["sale_price"] - sums["bonus"]
    sums["tax_15"] = sums["tax_base"] * TAX_RATE
    sums["net_profit"] = sums["seller_price"] - sums["effective_fee"] - sums["tax_15"]
    return sums


def print_sums(s):
    print("\n[2] СУММЫ ИЗ ОТЧЁТА:")
    print("    Seller price (ваша цена):       %14s" % format(s["seller_price"], ",.2f"))
    print("    Sale price (покупатель):        %14s" % format(s["sale_price"], ",.2f"))
    print("    Гросс-комиссия Ozon:            %14s" % format(s["gross_commission"], ",.2f"))
    print("    Логистика (удержано сверх):     %14s" % format(s["logistics"], ",.2f"))
    print("    Итого удержано (total):         %14s" % format(s["total_held"], ",.2f"))
    print("    Баллы за скидки:                %14s" % format(s["bonus"], ",.2f"))
    print("    Соинвестирование:               %14s" % format(s["coinvestment"], ",.2f"))
    print("    Звёзды:                         %14s" % format(s["stars"], ",.2f"))
    print("    ЭФФЕКТИВНАЯ КОМИССИЯ:           %14s" % format(s["effective_fee"], ",.2f"))
    print("\n[3] НАЛОГ И ПРИБЫЛЬ:")
    print("    Налоговая база (sale - bonus):  %14s" % format(s["tax_base"], ",.2f"))
    print("    Налог УСН 15%%:                  %14s" % format(s["tax_15"], ",.2f"))
    print("    Чистая прибыль:                 %14s" % format(s["net_profit"], ",.2f"))


DB_COLUMNS = {"seller_price": "seller_price_sum", "sale_price": "sale_price_sum",
              "gross_commission": "gross_commission_sum", "bonus": "bonus_sum",
              "coinvestment": "coinvestment_sum", "logistics": "logistics_sum",
              "total_held": "total_held_sum", "effective_fee": "effective_fee_sum",
              "stars": "stars_sum", "tax_base": "tax_base", "tax_15": "tax_15", "net_profit": "net_profit"}


def print_comparison(con, month_str, new):
    con.row_factory = sqlite3.Row
    old = con.execute("SELECT * FROM monthly_reports WHERE month = ?", (month_str,)).fetchone()
    if not old:
        print("\n[=] В базе за %s записи нет - сравнивать не с чем." % month_str)
        return
    print("\n[=] СВЕРКА С БАЗОЙ (%s): отчёт №%s, период %s..%s, документ %s"
          % (month_str, old["report_number"], old["period_start"], old["period_end"], old["report_date"]))
    worst = 0.0
    for key, col in DB_COLUMNS.items():
        diff = new[key] - (old[col] or 0.0)
        worst = max(worst, abs(diff))
        print("    %-18s новое %14s   в базе %14s   разница %10s"
              % (key, format(new[key], ",.2f"), format(old[col] or 0.0, ",.2f"), format(diff, ",.2f")))
    print("    Наибольшее расхождение: %s ₽" % format(worst, ",.2f"))


# ---------------------------------------------------------------- запись

def save(con, month_str, year, month, number, extra, rows, calculated, sums, force):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with con:
        existing = con.execute("SELECT report_number FROM monthly_reports WHERE month = ?", (month_str,)).fetchone()
        if existing and not force:
            raise RuntimeError("Month %s already loaded; use --force" % month_str)
        con.execute("DELETE FROM monthly_realization_rows WHERE month = ?", (month_str,))
        for row, calc in zip(rows, calculated):
            con.execute(
                "INSERT INTO monthly_realization_rows (month, row_number, sku, offer_id, barcode, item_name,"
                " seller_price, sale_price, quantity, commission_ratio, gross_commission, bonus, coinvestment,"
                " logistics, total_held, effective_fee, stars, is_return, raw_json)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (month_str, to_int(row["row_number"]), to_int(row["item_sku"]) if row["item_sku"] else None,
                 row["item_offer_id"], row["item_barcode"], row["item_name"],
                 calc["seller_price"], calc["sale_price"], calc["quantity"], to_float(row["commission_ratio"]),
                 calc["gross_commission"], calc["bonus"], calc["coinvestment"], calc["logistics"],
                 calc["total_held"], calc["effective_fee"], calc["stars"], calc["is_return"],
                 json.dumps(row, ensure_ascii=False)))
        con.execute(
            "INSERT OR REPLACE INTO monthly_reports (month, year, month_num, report_number, report_date,"
            " period_start, period_end, seller_price_sum, sale_price_sum, gross_commission_sum, bonus_sum,"
            " coinvestment_sum, logistics_sum, total_held_sum, effective_fee_sum, stars_sum, tax_base, tax_15,"
            " net_profit, fetched_at, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (month_str, year, month, number, iso(extra.get("DocDate")),
             iso(extra.get("StartDate")), iso(extra.get("StopDate")),
             sums["seller_price"], sums["sale_price"], sums["gross_commission"], sums["bonus"],
             sums["coinvestment"], sums["logistics"], sums["total_held"], sums["effective_fee"], sums["stars"],
             sums["tax_base"], sums["tax_15"], sums["net_profit"], now_str,
             json.dumps(extra, ensure_ascii=False)))


def run(month_str, force=False, dry_run=False, db_path=DB, fetch=fetch_report):
    year, month = (int(p) for p in month_str.split("-"))
    print("=" * 80)
    print("ЗАГРУЗКА ОТЧЁТА О РЕАЛИЗАЦИИ ИЗ OZON API (новая схема)")
    print("=" * 80)
    print("\n[1] Запрашиваем отчёт за: %s%s" % (month_str, "  (dry-run: запись в базу отключена)" if dry_run else ""))
    con = sqlite3.connect(db_path)
    try:
        init_tables(con)
        existing = con.execute("SELECT report_number, fetched_at FROM monthly_reports WHERE month = ?",
                               (month_str,)).fetchone()
        if existing and not force and not dry_run:
            print("\n[i] Месяц %s уже загружен: отчёт №%s, загружен %s" % (month_str, existing[0], existing[1]))
            print("    Для перезаписи используйте --force")
            return 0
        number, extra, text = fetch(year, month)
        rows = parse_rows(text)
        print("    Номер отчёта: %s" % number)
        print("    Период: %s - %s" % (iso(extra.get("StartDate")), iso(extra.get("StopDate"))))
        print("    Строк в отчёте: %d" % len(rows))
        if extra.get("Number") and str(extra["Number"]) != str(number):
            raise RuntimeError("Report number mismatch: %s vs %s" % (extra["Number"], number))
        calculated = [calc_row(r) for r in rows]
        sums = totals(calculated)
        print_sums(sums)
        if dry_run:
            print_comparison(con, month_str, sums)
            print("\n[dry-run] В базу ничего не записано.")
            return 0
        save(con, month_str, year, month, number, extra, rows, calculated, sums, force)
        print("\n[4] Сохранено: monthly_reports 1 запись (%s), monthly_realization_rows %d строк" % (month_str, len(rows)))
        return 0
    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--month", default=None, help="YYYY-MM")
    parser.add_argument("--force", action="store_true", help="перезаписать уже загруженный месяц")
    parser.add_argument("--dry-run", action="store_true", help="ничего не писать в базу, показать сверку")
    args, _ = parser.parse_known_args()
    if args.month:
        month_str = args.month
    else:
        prev = date.today() - relativedelta(months=1)
        month_str = "%d-%02d" % (prev.year, prev.month)
    raise SystemExit(run(month_str, force=args.force, dry_run=args.dry_run))


if __name__ == "__main__":
    main()
