# -*- coding: utf-8 -*-
"""unitka/organize_sheets.py - порядок, цвета и видимость вкладок Google Sheets.

    py -m unitka.organize_sheets                 показать план, ничего не менять
    py -m unitka.organize_sheets --apply         применить (сначала сохраняет копию раскладки в _logs)
    py -m unitka.organize_sheets --restore ФАЙЛ  вернуть раскладку из копии

Не переименовывает, не удаляет и не очищает листы: меняются только порядок, цвет вкладки и признак «скрыт».
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

# (код, название, цвет RGB 0..1, видимость, листы по порядку)
GROUPS = [
    ("A", "Каждый день", (0.18, 0.62, 0.33), True,
     ["План действий", "ПУЛЬТ", "🚀 ДАШБОРД", "Юнит-сводка", "Воронка"]),
    ("B", "Раз в неделю", (0.26, 0.52, 0.96), True,
     ["KPI", "Стратегии", "Закупки", "Прогноз", "Деньги в товаре", "P&L", "Возвраты",
      "Дебиторка / Выплаты", "ABC/XYZ"]),
    ("C", "Раз в месяц", (0.61, 0.15, 0.69), True,
     ["Юнит экономика", "ДДС", "Налоги", "Баланс", "Оборотный капитал", "Сезонность",
      "Сверка с Ozon", "ABC/XYZ (все)"]),
    ("D", "Ввод данных", (1.0, 0.6, 0.0), True,
     ["НАСТРОЙКИ", "План", "ДДС Ввод", "Ручной ввод", "ВВОД", "КАПИТАЛ"]),
    ("E", "Справка", (0.6, 0.6, 0.6), True,
     ["📖 ИНСТРУКЦИЯ ФИНБЛОК", "ИНСТРУКЦИЯ", "Журнал изменений"]),
    ("F", "Архив (скрыт)", (0.3, 0.3, 0.3), False,
     ["СЕГОДНЯ", "ДЕЛАЙ", "ЦЕНЫ", "ЗАМОРОЗКА", "ДЕНЬГИ", "РЕЗУЛЬТАТ", "ФАКТ", "Чат с ИИ"]),
]


def _key(title: str) -> str:
    return " ".join(str(title).split()).casefold()


def build_plan(sheets: list[dict]) -> list[dict]:
    """sheets - список properties из fetch_sheet_metadata. Возвращает новый порядок."""
    by_key = {_key(s["title"]): s for s in sheets}
    plan, used = [], set()
    for code, group, color, visible, titles in GROUPS:
        for title in titles:
            s = by_key.get(_key(title))
            if s is None or s["sheetId"] in used:
                continue
            used.add(s["sheetId"])
            plan.append({"sheetId": s["sheetId"], "title": s["title"], "group": group, "code": code,
                         "old_index": s.get("index", 0), "old_hidden": bool(s.get("hidden", False)),
                         "new_hidden": not visible, "color": color})
    for s in sorted(sheets, key=lambda x: x.get("index", 0)):
        if s["sheetId"] in used:
            continue
        plan.append({"sheetId": s["sheetId"], "title": s["title"], "group": "Не в списке (остаётся как есть)",
                     "code": "?", "old_index": s.get("index", 0), "old_hidden": bool(s.get("hidden", False)),
                     "new_hidden": bool(s.get("hidden", False)), "color": None})
    for i, item in enumerate(plan):
        item["new_index"] = i
    # хотя бы одна вкладка должна остаться видимой
    if plan and all(p["new_hidden"] for p in plan):
        plan[0]["new_hidden"] = False
    return plan


def _color(rgb):
    return {"red": rgb[0], "green": rgb[1], "blue": rgb[2]}


def build_requests(plan: list[dict]) -> list[dict]:
    reqs = []
    for item in plan:
        props = {"sheetId": item["sheetId"], "index": item["new_index"], "hidden": item["new_hidden"]}
        fields = "index,hidden"
        if item["color"] is not None:
            props["tabColorStyle"] = {"rgbColor": _color(item["color"])}
            fields += ",tabColorStyle"
        reqs.append({"updateSheetProperties": {"properties": props, "fields": fields}})
    return reqs


def snapshot(sheets: list[dict]) -> list[dict]:
    out = []
    for s in sorted(sheets, key=lambda x: x.get("index", 0)):
        out.append({"sheetId": s["sheetId"], "title": s["title"], "index": s.get("index", 0),
                    "hidden": bool(s.get("hidden", False)), "tabColorStyle": s.get("tabColorStyle")})
    return out


def restore_requests(saved: list[dict]) -> list[dict]:
    reqs = []
    for s in sorted(saved, key=lambda x: x["index"]):
        props = {"sheetId": s["sheetId"], "index": s["index"], "hidden": s["hidden"]}
        if s.get("tabColorStyle"):
            props["tabColorStyle"] = s["tabColorStyle"]
        reqs.append({"updateSheetProperties": {"properties": props, "fields": "index,hidden,tabColorStyle"}})
    return reqs


def print_plan(plan: list[dict]) -> None:
    print("%-3s %-8s %-26s %-6s %-22s" % ("№", "Было", "Лист", "Скрыт", "Группа"))
    for it in plan:
        hid = {(False, False): "нет", (True, True): "да", (True, False): "покажем",
               (False, True): "скроем"}[(it["old_hidden"], it["new_hidden"])]
        print("%-3d %-8d %-26s %-6s %-22s" % (it["new_index"] + 1, it["old_index"] + 1, it["title"][:26], hid, it["group"]))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Порядок и видимость вкладок Google Sheets")
    ap.add_argument("--apply", action="store_true", help="применить изменения")
    ap.add_argument("--restore", metavar="ФАЙЛ", help="вернуть раскладку из копии")
    args = ap.parse_args()

    import gspread
    from google.oauth2.service_account import Credentials
    from . import config
    creds = Credentials.from_service_account_file(str(config.CREDENTIALS), scopes=SCOPES)
    client = gspread.authorize(creds)
    client.set_timeout((10, 60))
    sh = client.open_by_key(config.SHEET_ID)
    sheets = [s["properties"] for s in sh.fetch_sheet_metadata()["sheets"]]

    if args.restore:
        saved = json.loads(Path(args.restore).read_text(encoding="utf-8"))
        sh.batch_update({"requests": restore_requests(saved)})
        print("Раскладка восстановлена из %s" % args.restore)
        return 0

    plan = build_plan(sheets)
    print_plan(plan)
    unknown = [p["title"] for p in plan if p["code"] == "?"]
    if unknown:
        print("\nЛисты вне списка (поставлены в конец без изменений): %s" % ", ".join(unknown))
    if not args.apply:
        print("\nРежим просмотра: ничего не изменено. Для применения добавьте --apply.")
        return 0

    folder = Path(config.PROJECT) / "_logs"
    folder.mkdir(parents=True, exist_ok=True)
    backup = folder / ("sheet_layout_backup_%s.json" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    backup.write_text(json.dumps(snapshot(sheets), ensure_ascii=False, indent=2), encoding="utf-8")
    sh.batch_update({"requests": build_requests(plan)})
    print("\nГотово. Копия прежней раскладки: %s" % backup)
    print("Вернуть: py -m unitka.organize_sheets --restore \"%s\"" % backup)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
