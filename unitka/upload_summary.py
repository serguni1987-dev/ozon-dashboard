"""Итог загрузки воронки для менеджера: разбор лога загрузчика и понятные сообщения."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

SUMMARY_RE = re.compile(
    r"ИТОГ ЗАГРУЗКИ: строк=(\d+); пропущено=(\d+); "
    r"период=(\d{4}-\d{2}-\d{2}|нет)\.\.(\d{4}-\d{2}-\d{2}|нет)")
STALE_DAYS = 7
ERROR_TEXT = ("Файл не загрузился. Проверьте, что это отчёт Ozon с аналитикой по товарам "
              "в формате .xlsx. Если повторится, сообщите разработчику.")


def safe_upload_name(original, now):
    name = Path(str(original or "").replace("\\", "/")).stem
    clean = re.sub(r"[^\w\-]+", "_", name).strip("_")[:80] or "report"
    return f"{now:%Y%m%d_%H%M%S}_{clean}.xlsx"


def parse_import_summary(text):
    found = None
    for found in SUMMARY_RE.finditer(text or ""):
        pass
    if found is None:
        return None
    rows, skipped, first, last = found.groups()
    return {"rows": int(rows), "skipped": int(skipped),
            "date_from": None if first == "нет" else date.fromisoformat(first),
            "date_to": None if last == "нет" else date.fromisoformat(last)}


def describe_import(returncode, summary, today):
    if returncode or not summary or summary["rows"] <= 0 or summary["date_to"] is None:
        return "error", ERROR_TEXT
    last = summary["date_to"]
    note = f" Пропущено строк: {summary['skipped']}." if summary["skipped"] else ""
    age = (today - last).days
    if age > STALE_DAYS:
        return "warn", (f"Загружено строк: {summary['rows']}, но данные в файле только по "
                        f"{last:%d.%m.%Y}: это {age} дн. назад. Скачайте свежий отчёт в кабинете "
                        f"Ozon и загрузите ещё раз.{note}")
    return "ok", f"Загружено строк: {summary['rows']}. Данные в файле по {last:%d.%m.%Y}.{note}"
