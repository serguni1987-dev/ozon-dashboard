# -*- coding: utf-8 -*-
"""unitka/checklist.py - статусы задач «Сегодня» в отдельном файле checklist.db.

Основную базу ozon.db этот модуль не открывает: так «Пульт» не мешает ночному запуску
и статусы не теряются при восстановлении базы из копии.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime

NEW, IN_PROGRESS, DONE, DISMISSED = "new", "in_progress", "done", "dismissed"
STATUSES = (NEW, IN_PROGRESS, DONE, DISMISSED)
RETURNED = "returned"          # отмечена как сделанная, но проблема осталась после пересчёта
RECUR_HOURS = 36               # ночной пересчёт точно прошёл за это время

DDL = """
CREATE TABLE IF NOT EXISTS task_status (
    rule_id TEXT NOT NULL, sku TEXT NOT NULL, status TEXT NOT NULL,
    note TEXT DEFAULT '', updated_at TEXT NOT NULL,
    PRIMARY KEY (rule_id, sku)
);
CREATE TABLE IF NOT EXISTS task_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
    rule_id TEXT NOT NULL, sku TEXT NOT NULL, status TEXT NOT NULL, note TEXT DEFAULT ''
);
"""


def _connect(path: str) -> sqlite3.Connection:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.executescript(DDL)
    return conn


def get_all(path: str) -> dict:
    conn = _connect(path)
    try:
        rows = conn.execute("SELECT rule_id, sku, status, note, updated_at FROM task_status").fetchall()
    finally:
        conn.close()
    return {(r[0], r[1]): {"status": r[2], "note": r[3], "updated_at": r[4]} for r in rows}


def set_status(path: str, rule_id: str, sku: str, status: str, note: str = "", now: datetime | None = None) -> None:
    if status not in STATUSES:
        raise ValueError("Unknown status: %r" % (status,))
    stamp = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO task_status (rule_id, sku, status, note, updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(rule_id, sku) DO UPDATE SET status=excluded.status, note=excluded.note, "
                "updated_at=excluded.updated_at", (rule_id, str(sku), status, note, stamp))
            conn.execute("INSERT INTO task_log (ts, rule_id, sku, status, note) VALUES (?,?,?,?,?)",
                         (stamp, rule_id, str(sku), status, note))
    finally:
        conn.close()


def effective_state(record: dict | None, now: datetime | None = None) -> str:
    """Состояние для показа: new / in_progress / done / dismissed / returned."""
    if not record:
        return NEW
    status = record["status"]
    if status == DONE:
        try:
            done_at = datetime.strptime(record["updated_at"], "%Y-%m-%d %H:%M:%S")
        except (KeyError, ValueError):
            return DONE
        if ((now or datetime.now()) - done_at).total_seconds() > RECUR_HOURS * 3600:
            return RETURNED
    return status
