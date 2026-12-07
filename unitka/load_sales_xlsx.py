"""unitka/load_sales_xlsx.py — загрузка воронки из xlsx Ozon."""
import argparse
import sys
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from .db import connect

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent.parent / "app"
DOWNLOADS = APP_DIR / "downloads"

COLUMN_KEYS = {
    "sku": ["sku"],
    "offer_id": ["артикул продавца", "артикул"],
    "name": ["товары"],
    "date": ["день"],
    "impressions": ["показы всего"],
    "views": ["посещения карточки"],
    "cart": ["добавления в корзину всего"],
    "orders": ["заказано товаров"],
    "buyouts": ["выкуплено товаров"],
    "position": ["позиция в поиске"],
    "drr": ["дрр"],
    "avg_price": ["средняя цена"],
    "price_index": ["индекс цен"],
    "discount_pct": ["скидка от медианной"],
    "reviews_count": ["отзывы"],
    "rating": ["рейтинг товара"],
}

def _find_col(headers, keys):
    for i, h in enumerate(headers):
        if not h:
            continue
        for key in keys:
            if key in h:
                return i
    return None

def _to_num(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return 0
    if isinstance(v, (int, float)):
        return v
    s = str(v).replace(" ", "").replace(",", ".").replace("%", "").strip()
    if s in ("", "–", "-", "nan"):
        return 0
    try:
        return float(s)
    except ValueError:
        return 0

def _parse_date(v):
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None

def _read_xlsx_safe(path):
    try:
        df = pd.read_excel(path, engine="calamine", header=None)
        logger.info("Прочитано через calamine: %s строк, %s колонок", df.shape[0], df.shape[1])
        return df
    except Exception as e:
        logger.warning("calamine не смог: %s", e)
        df = pd.read_excel(path, engine="openpyxl", header=None)
        logger.info("Прочитано через openpyxl: %s строк", df.shape[0])
        return df

def _build_headers(df, max_header_rows=20):
    sku_row = None
    sku_col = None
    for i in range(min(max_header_rows, len(df))):
        row = df.iloc[i].tolist()
        for j, v in enumerate(row):
            if v is not None and not (isinstance(v, float) and pd.isna(v)):
                if str(v).strip().lower() == "sku":
                    sku_row = i
                    sku_col = j
                    break
        if sku_row is not None:
            break

    if sku_row is None:
        return None, None, None

    data_start = None
    if sku_col is not None:
        for i in range(sku_row + 1, len(df)):
            v = df.iloc[i, sku_col]
            if v is not None and not (isinstance(v, float) and pd.isna(v)):
                s = str(v).strip()
                if s.replace(".", "").isdigit():
                    data_start = i
                    break
    if data_start is None:
        data_start = sku_row + 2

    # Собираем заголовки каждой колонки через пробел.
    # Берём ТОЛЬКО строки с названиями (группа + название колонки), без строки-описания:
    # описание «Показы всего» содержит слова «посещения карточки», из-за чего
    # views раньше находились в колонке показов (impressions == views во всех строках).
    header_rows_end = min(sku_row + 2, data_start)
    headers = []
    for j in range(df.shape[1]):
        parts = []
        for i in range(header_rows_end):
            v = df.iloc[i, j]
            if v is not None and not (isinstance(v, float) and pd.isna(v)):
                s = str(v).strip()
                if s and s not in parts:
                    parts.append(s)
        header = " ".join(parts).lower().replace("\n", " ").replace("\r", " ")
        headers.append(header)

    return headers, data_start, sku_col

def ensure_table(conn):
    """Создаёт analytics_manual, если её ещё нет, и уникальный индекс для идемпотентности."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS analytics_manual (
            date TEXT NOT NULL,
            sku TEXT NOT NULL,
            offer_id TEXT, name TEXT,
            impressions INTEGER DEFAULT 0, views INTEGER DEFAULT 0,
            cart INTEGER DEFAULT 0, orders INTEGER DEFAULT 0,
            buyouts INTEGER DEFAULT 0,
            position REAL, drr REAL, avg_price REAL, price_index REAL,
            discount_pct REAL, reviews_count INTEGER, rating REAL,
            source_file TEXT, loaded_at TEXT
        )
    """)
    # Уникальность (date, sku): повторная загрузка того же отчёта не создаёт дублей.
    # Сначала убираем возможные дубли от прошлых загрузок без индекса.
    conn.execute("""
        DELETE FROM analytics_manual WHERE rowid NOT IN (
            SELECT rowid FROM analytics_manual am2
            WHERE am2.rowid = (
                SELECT rowid FROM analytics_manual a
                WHERE a.date = analytics_manual.date AND a.sku = analytics_manual.sku
                ORDER BY a.loaded_at DESC, a.rowid DESC LIMIT 1))
    """)
    try:
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_am_date_sku ON analytics_manual(date, sku)")
    except Exception as e:
        logger.warning("Уникальный индекс не создан (останутся дубли): %s", e)
    conn.commit()

def incomplete_last_day(row_dates, min_ratio=0.5, min_days=3):
    """Последний день отчёта «недосчитан», если строк меньше min_ratio от медианы остальных.
    Возвращает (дата, строк, медиана) или None."""
    from collections import Counter
    counts = Counter(d for d in row_dates if d)
    if len(counts) < min_days:
        return None
    days = sorted(counts)
    last = days[-1]
    rest = sorted(counts[d] for d in days[:-1])
    mid = len(rest) // 2
    median = rest[mid] if len(rest) % 2 else (rest[mid - 1] + rest[mid]) / 2
    if median > 0 and counts[last] < median * min_ratio:
        return last, counts[last], median
    return None


def load_file(path, date_str=None):
    if date_str is None:
        date_str = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")

    logger.info("Читаю файл: %s (дата файла %s)", path.name, date_str)
    df = _read_xlsx_safe(path)

    headers, data_start, sku_col = _build_headers(df)
    if headers is None:
        logger.error("Не нашёл заголовки")
        return None

    logger.info("Заголовки найдены, данные с строки %s", data_start)

    cols = {}
    for field, keys in COLUMN_KEYS.items():
        idx = _find_col(headers, keys)
        cols[field] = idx
        if idx is not None and field in ("rating", "reviews_count", "avg_price", "price_index"):
            logger.info("Нашёл '%s' в колонке [%s] (%s)", field, idx, headers[idx][:60])

    if cols["sku"] is None:
        logger.error("Критично: не нашёл колонку SKU.")
        return None

    conn = connect()
    ensure_table(conn)
    cur = conn.cursor()
    saved = 0
    skipped = 0
    row_dates = []

    for i in range(data_start, len(df)):
        row_vals = df.iloc[i].tolist()
        sku_val = row_vals[cols["sku"]] if cols["sku"] < len(row_vals) else None
        if sku_val is None or (isinstance(sku_val, float) and pd.isna(sku_val)):
            skipped += 1
            continue

        sku = str(sku_val).strip()
        if sku.endswith(".0"):
            sku = sku[:-2]
        if not sku or not sku.replace(".", "").isdigit():
            skipped += 1
            continue

        def get(field):
            idx = cols.get(field)
            if idx is None or idx >= len(row_vals):
                return None
            v = row_vals[idx]
            if isinstance(v, float) and pd.isna(v):
                return None
            return v

        row_date = _parse_date(get("date")) or date_str

        cur.execute("""
            INSERT OR REPLACE INTO analytics_manual
            (date, sku, offer_id, name, impressions, views, cart, orders, buyouts,
             position, drr, avg_price, price_index, discount_pct, reviews_count, rating,
             source_file, loaded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            row_date, sku,
            str(get("offer_id")) if get("offer_id") else None,
            str(get("name")) if get("name") else None,
            int(_to_num(get("impressions"))),
            int(_to_num(get("views"))),
            int(_to_num(get("cart"))),
            int(_to_num(get("orders"))),
            int(_to_num(get("buyouts"))),
            _to_num(get("position")) or None,
            _to_num(get("drr")) or None,
            _to_num(get("avg_price")) or None,
            _to_num(get("price_index")) or None,
            _to_num(get("discount_pct")) or None,
            int(_to_num(get("reviews_count"))),
            _to_num(get("rating")) or None,
            path.name, datetime.now().isoformat(),
        ))
        saved += 1
        row_dates.append(row_date)

    conn.commit()
    conn.close()
    logger.info("Сохранено строк: %s, пропущено: %s", saved, skipped)
    logger.info("ИТОГ ЗАГРУЗКИ: строк=%s; пропущено=%s; период=%s..%s", saved, skipped,
                min(row_dates) if row_dates else "нет", max(row_dates) if row_dates else "нет")
    gap = incomplete_last_day(row_dates)
    if gap:
        logger.warning("Последний день отчёта %s неполный: %s строк при обычных ~%d "
                       "(Ozon, вероятно, не досчитал день) — загрузите отчёт позже",
                       gap[0], gap[1], gap[2])
    return saved


REPORT_GLOB = "*analytics_report_daily_*.xlsx"


def pick_latest_report(folder):
    def newest(paths):
        return sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)

    reports = newest(folder.glob(REPORT_GLOB))
    if reports:
        return reports[0]
    others = newest(folder.glob("*.xlsx"))
    if others:
        logger.warning("Нет файлов %s, беру самый свежий .xlsx: %s", REPORT_GLOB, others[0].name)
        return others[0]
    return None


def main():
    parser = argparse.ArgumentParser(description="Загрузка воронки из xlsx Ozon")
    parser.add_argument("--file", help="Путь к конкретному .xlsx")
    parser.add_argument("--date", help="Дата среза YYYY-MM-DD")
    args = parser.parse_args()

    if args.file:
        path = Path(args.file)
        if not path.exists():
            logger.error("Файл не найден: %s", path)
            return
        return 1 if load_file(path, args.date) is None else 0

    if not DOWNLOADS.exists():
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        logger.warning("Папка %s создана.", DOWNLOADS)
        return

    path = pick_latest_report(DOWNLOADS)
    if path is None:
        logger.warning("В %s нет .xlsx файлов.", DOWNLOADS)
        return

    return 1 if load_file(path, args.date) is None else 0


if __name__ == "__main__":
    sys.exit(main())
