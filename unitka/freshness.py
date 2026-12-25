# -*- coding: utf-8 -*-
"""unitka/freshness.py - свежесть данных в базе: период, время загрузки, статус по каждому источнику.

Только чтение: модуль получает открытое соединение SQLite и ничего не пишет.
Пороги ожидания заданы в SOURCES: для таблиц с датой - в днях, для таблиц с отметкой времени - в часах.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

OK, STALE, OLD, EMPTY, MISSING = "ok", "stale", "old", "empty", "missing"
INFO = "info"
STATUS_TEXT = {
    OK: "🟢 Свежо",
    STALE: "🟡 Устарело",
    OLD: "🔴 Давно не обновлялось",
    EMPTY: "⚪ Нет данных",
    MISSING: "⚫ Таблицы нет",
    INFO: "\u2139\ufe0f \u0421\u043f\u0440\u0430\u0432\u043e\u0447\u043d\u043e",
}

# kind: date - колонка с датой, ts - отметка времени, month - 'ГГГГ-ММ', period - 'ГГГГ-ММ-ДД_ГГГГ-ММ-ДД'
SOURCES = [
    dict(name="Цены и индекс цен", table="current_prices", col="fetched_at", kind="ts", limit=26, mode="авто"),
    dict(name="Остатки сейчас", table="current_stocks", col="fetched_at", kind="ts", limit=26, mode="авто"),
    dict(name="Остатки по дням", table="stock_daily", col="date", kind="date", limit=1, mode="авто"),
    dict(name="Начисления Ozon (деньги)", table="accruals", col="date", kind="date", limit=2, mode="авто",
         loaded_sql="SELECT MAX(fetched_at) FROM load_log"),
    dict(name="Реализация по дням", table="realization_daily", col="date", kind="date", limit=2, mode="авто",
         loaded_col="fetched_at", status_from_loaded=True,
         loaded_sql="SELECT MAX(fetched_at) FROM load_log WHERE status='ok'",
         error_sql="SELECT COUNT(*) FROM load_log WHERE status='error' AND date >= ?",
         note="Статус - по последней успешной загрузке: начисления появляются после доставки, дни без них - норма."),
    dict(name="Отправления (заказы)", table="postings_daily", col="date", kind="date", limit=3, mode="авто", info=True,
         note="Дата последнего заказа: дни без заказов - норма. Сбой загрузки виден по статусу ночного запуска."),
    dict(name="Месячный отчёт о реализации", table="monthly_reports", col="month", kind="month", mode="авто",
         loaded_col="fetched_at", note="Ozon выпускает отчёт за прошлый месяц до 8-го числа."),
    dict(name="Воронка и аналитика (вручную)", table="analytics_manual", col="date", kind="date", limit=7,
         mode="вручную", loaded_col="loaded_at",
         note="Загрузите отчёт Ozon .xlsx в разделе «Чат», боковая панель."),
    dict(name="Возвраты", table="returns_daily", col="date", kind="date", limit=30, info=True, mode="авто",
         loaded_col="fetched_at", note="Возвратов мало, редкие даты - норма. Давность не оценивается: API за последние 30 дней возвратов не отдаёт."),
    dict(name="Прогноз продаж", table="forecast", col="created_at", kind="ts", limit=36, mode="авто"),
    dict(name="Рейтинг контента", table="sku_content_rating", col="updated_at", kind="ts", limit=36, mode="авто"),
    dict(name="ABC/XYZ", table="abc_xyz", col="period", kind="period", limit=14, mode="авто",
         loaded_col="fetched_at", info=True, note="\u041d\u043e\u0432\u044b\u0439 \u0440\u0430\u0441\u0447\u0451\u0442 ABC/XYZ \u043d\u0430 \u0441\u043e\u0433\u043b\u0430\u0441\u043e\u0432\u0430\u043d\u0438\u0438 \u0438 \u043d\u0435 \u043f\u0443\u0431\u043b\u0438\u043a\u0443\u0435\u0442\u0441\u044f; \u043b\u0438\u0441\u0442 \u043f\u043e\u043a\u0430\u0437\u044b\u0432\u0430\u0435\u0442 \u043f\u043e\u0441\u043b\u0435\u0434\u043d\u0438\u0439 \u043e\u043f\u0443\u0431\u043b\u0438\u043a\u043e\u0432\u0430\u043d\u043d\u044b\u0439 \u0441\u043d\u0438\u043c\u043e\u043a."),
    dict(name="Реклама (Performance API)", table="ad_campaigns_daily", col="date", kind="date", limit=3,
         mode="авто", unused_if_empty=True,
         note="Строк нет: платная реклама не ведётся или загрузка не подключена."),
    dict(name="Отзывы", table="sku_reviews", col="fetched_at", kind="ts", limit=36, mode="авто",
         unused_if_empty=True, note="Загрузка отзывов не подключена."),
    dict(name="Себестоимость (история)", table="product_cost_history", col="date_from", kind="date", limit=120, info=True,
         mode="вручную", note="Если закупочные цены менялись, обновите себестоимость."),
]


def _parse_dt(text) -> datetime | None:
    if not text:
        return None
    s = str(text).strip().replace("T", " ").replace("Z", "")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:26] if "." in s else s, fmt)
        except ValueError:
            continue
    return None


def _parse_day(text) -> date | None:
    dt = _parse_dt(str(text)[:10]) if text else None
    return dt.date() if dt else None


def _scalar(conn, sql):
    try:
        row = conn.execute(sql).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def _table_exists(conn, table) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _classify(age, limit) -> str:
    if age <= limit:
        return OK
    return STALE if age <= limit * 3 else OLD


def _age_text(age_hours: float) -> str:
    if age_hours < 1:
        return "меньше часа назад"
    if age_hours < 48:
        return "%d ч назад" % round(age_hours)
    return "%d дн назад" % round(age_hours / 24)


def _previous_month(d: date) -> date:
    return (d.replace(day=1) - timedelta(days=1)).replace(day=1)


def collect(conn, now: datetime | None = None) -> list[dict]:
    """Список источников со статусами. Не бросает исключений из-за отсутствия таблиц."""
    now = now or datetime.now()
    today = now.date()
    out = []
    for src in SOURCES:
        item = {"name": src["name"], "table": src["table"], "mode": src["mode"], "rows": 0,
                "period_from": "", "period_to": "", "loaded_at": "", "age": "",
                "status": MISSING, "note": src.get("note", "")}
        out.append(item)
        if not _table_exists(conn, src["table"]):
            continue
        table, col = src["table"], src["col"]
        rows = _scalar(conn, "SELECT COUNT(*) FROM %s" % table) or 0
        item["rows"] = rows
        if rows == 0:
            item["status"] = EMPTY
            if not src.get("unused_if_empty"):
                item["note"] = (item["note"] + " Таблица пуста.").strip()
            continue
        first = _scalar(conn, "SELECT MIN(%s) FROM %s WHERE %s IS NOT NULL AND %s <> ''" % (col, table, col, col))
        last = _scalar(conn, "SELECT MAX(%s) FROM %s WHERE %s IS NOT NULL AND %s <> ''" % (col, table, col, col))
        loaded = None
        if src.get("loaded_sql"):
            loaded = _scalar(conn, src["loaded_sql"])
        elif src.get("loaded_col"):
            loaded = _scalar(conn, "SELECT MAX(%s) FROM %s" % (src["loaded_col"], table))
        elif src["kind"] == "ts":
            loaded = last
        if loaded:
            dt = _parse_dt(loaded)
            item["loaded_at"] = dt.strftime("%d.%m.%Y %H:%M") if dt else str(loaded)

        kind = src["kind"]
        try:
            if kind == "ts":
                dt = _parse_dt(last)
                age_h = (now - dt).total_seconds() / 3600
                item["period_to"] = dt.strftime("%d.%m.%Y %H:%M")
                item["age"] = _age_text(age_h)
                item["status"] = _classify(age_h, src["limit"])
            elif kind == "date":
                d_last, d_first = _parse_day(last), _parse_day(first)
                lag = (today - d_last).days
                item["period_from"], item["period_to"] = d_first.strftime("%d.%m.%Y"), d_last.strftime("%d.%m.%Y")
                item["age"] = "данные по %s (%s дн назад)" % (d_last.strftime("%d.%m"), lag) if lag > 0 else "данные по сегодня"
                item["status"] = _classify(lag, src["limit"])
            elif kind == "period":
                ends = [p.split("_")[1] for (p,) in conn.execute("SELECT DISTINCT %s FROM %s" % (col, table))
                        if p and "_" in p]
                d_last = max(_parse_day(e) for e in ends)
                lag = (today - d_last).days
                item["period_from"], item["period_to"] = "", d_last.strftime("%d.%m.%Y")
                item["age"] = "последний период по %s (%s дн назад)" % (d_last.strftime("%d.%m"), lag)
                item["status"] = _classify(lag, src["limit"])
            elif kind == "month":
                latest = str(last)[:7]
                prev = _previous_month(today)
                prev_s, prevprev_s = prev.strftime("%Y-%m"), _previous_month(prev).strftime("%Y-%m")
                item["period_from"], item["period_to"] = str(first)[:7], latest
                if latest >= prev_s:
                    item["status"] = OK
                    item["age"] = "есть отчёт за %s" % latest
                elif today.day <= 5:
                    item["status"] = OK if latest >= prevprev_s else STALE
                    item["age"] = "отчёт за %s ожидается до 5-8 числа" % prev_s
                elif today.day <= 8:
                    item["status"] = STALE
                    item["age"] = "нет отчёта за %s (Ozon выпускает до 8-го)" % prev_s
                else:
                    item["status"] = OLD
                    item["age"] = "нет отчёта за %s" % prev_s
        except (TypeError, ValueError, IndexError, AttributeError):
            item["status"] = STALE
            item["note"] = (item["note"] + " Не удалось разобрать даты.").strip()
        if src.get("status_from_loaded"):
            hb = _parse_dt(_scalar(conn, src["loaded_sql"]))
            if hb:
                item["status"] = _classify((now - hb).total_seconds() / 3600, 26)
            since = (today - timedelta(days=7)).isoformat()
            if src.get("error_sql") and item["status"] == OK and conn.execute(src["error_sql"], (since,)).fetchone()[0]:
                item["status"] = STALE
                item["note"] += " Есть дни с ошибкой загрузки за последнюю неделю."
        if src.get("info"):
            item["status"] = INFO
    return out


def summary(items: list[dict]) -> dict:
    counts = {k: 0 for k in STATUS_TEXT}
    for it in items:
        counts[it["status"]] += 1
    return counts
