"""Отмены по вине продавца: предупреждение для «Сегодня»."""
from __future__ import annotations

import sqlite3
from datetime import timedelta

DAYS = 14
SHOWN = 5

SQL = """SELECT substr(date, 1, 10),
       CASE WHEN json_valid(raw_json) THEN json_extract(raw_json, '$.products[0].offer_id') END,
       CASE WHEN json_valid(raw_json) THEN json_extract(raw_json, '$.cancellation.cancel_reason') END
  FROM postings_daily
 WHERE is_cancelled = 1 AND substr(date, 1, 10) >= ?
   AND CASE WHEN json_valid(raw_json) THEN json_extract(raw_json, '$.cancellation.cancellation_type') END = 'seller'
   AND COALESCE(CASE WHEN json_valid(raw_json) THEN json_extract(raw_json, '$.cancellation.affect_cancellation_rating') END, 1) != 0
 ORDER BY date DESC, id DESC"""


def summary(con, today):
    """None, если отмен нет; иначе {"level": "warning", "text": ...}."""
    since = (today - timedelta(days=DAYS)).isoformat()
    try:
        rows = con.execute(SQL, (since,)).fetchall()
    except sqlite3.Error:
        return None
    if not rows:
        return None
    shown = "; ".join(f"{d[8:10]}.{d[5:7]}.{d[:4]} {offer or '?'}" for d, offer, _reason in rows[:SHOWN])
    more = "…" if len(rows) > SHOWN else ""
    reasons = ", ".join(sorted({reason for _d, _o, reason in rows if reason})) or "не указана"
    text = (f"Отмены по вине продавца за {DAYS} дн.: {len(rows)} ({shown}{more}). Причина: {reasons}. "
            "Такие отмены учитываются в рейтинге Ozon: проверьте остаток и обнулите его в кабинете, если товара нет.")
    return {"level": "warning", "text": text}
