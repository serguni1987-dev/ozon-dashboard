"""Срок ограничения для акций: ночной снимок из Ozon и предупреждение для «Сегодня»."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone

WARN_DAYS = 7
CRIT_DAYS = 3
STALE_DAYS = 3

DDL = """CREATE TABLE IF NOT EXISTS limit_timer (
    offer_id TEXT PRIMARY KEY, product_id INTEGER, expired_at TEXT, state TEXT, fetched_at TEXT)"""


def _parse(value):
    parsed = datetime.fromisoformat(re.sub(r"\.\d+", "", value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def save_snapshot(con, groups, now):
    """Заменяет снимок. Пустой ответ Ozon старый снимок не стирает."""
    stamp = now.strftime("%Y-%m-%dT%H:%M:%S")
    rows = [(offer, pid, expired, state, stamp)
            for state in ("ok", "renew", "inactive") for offer, pid, expired in groups.get(state, [])]
    if not rows:
        return 0
    with con:
        con.execute(DDL)
        con.execute("DELETE FROM limit_timer")
        con.executemany("INSERT INTO limit_timer VALUES (?, ?, ?, ?, ?)", rows)
    return len(rows)


def summary(con, now):
    """None, если предупреждать не о чем; иначе {"level": "warning" | "error", "text": ...}."""
    try:
        rows = con.execute("SELECT expired_at, state, fetched_at FROM limit_timer").fetchall()
    except sqlite3.OperationalError:
        return None
    if not rows:
        return None
    loaded = _parse(max(r[2] for r in rows))
    if now - loaded > timedelta(days=STALE_DAYS):
        return {"level": "warning", "text": f"Сроки ограничения для акций не обновлялись с {loaded:%d.%m.%Y}: "
                                            "ночное чтение не отработало. Проверьте их на странице «Ограничение в акциях»."}
    dates = sorted(_parse(r[0]) for r in rows if r[1] != "inactive" and r[0])
    if not dates:
        return None
    soonest = dates[0]
    left = (soonest - now).total_seconds() / 86400
    if left > WARN_DAYS:
        return None
    due = sum(1 for d in dates if d - now <= timedelta(days=WARN_DAYS))
    if left <= 0:
        text = (f"Срок ограничения для акций уже истёк у {due} SKU из {len(dates)}: акции могут ставить цену ниже порога. "
                "Продлите на странице «Ограничение в акциях».")
    else:
        days = (soonest.date() - now.date()).days
        text = (f"Срок ограничения для акций истекает через {days} дн. ({soonest:%d.%m.%Y}): {due} SKU из {len(dates)}. "
                "Продлите на странице «Ограничение в акциях».")
    text += f" Данные на {loaded:%d.%m.%Y}."
    return {"level": "error" if left <= CRIT_DAYS else "warning", "text": text}
