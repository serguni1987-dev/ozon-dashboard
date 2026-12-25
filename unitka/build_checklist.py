# -*- coding: utf-8 -*-
"""unitka/build_checklist.py - лист «ЧЕК-ЛИСТ» в Google Sheets: свежесть данных и ежедневные шаги менеджера.

    py -m unitka.build_checklist --dry-run   показать содержимое, в таблицу не писать
    py -m unitka.build_checklist             создать лист первым; если он есть - обновить только блок свежести
    py -m unitka.build_checklist --refresh   обновить только блок свежести (галочки не трогаются)
    py -m unitka.build_checklist --rebuild   пересоздать весь лист (галочки сбросятся)
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import freshness

TITLE = "ЧЕК-ЛИСТ"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
N_COLS = 6
FRESH_FIRST_ROW = 6          # 1-based: строка заголовка таблицы свежести

# (когда, лист, что сделать, как понять, что всё в порядке, если не так)
DAILY = [
    ("Каждый день", TITLE, "Посмотреть блок «Свежесть данных» выше.",
     "Нет красных строк, кроме «Воронка и аналитика (вручную)».",
     "Красные цены, остатки или начисления: ежедневный запуск не отработал. Проверить VPN и последний лог в _logs."),
    ("Каждый день", TITLE,
     "В программе «Пульт Ozon AI» открыть страницу «Сегодня» и разобрать карточки сверху: сначала «Отрицательная маржа» и «Цена ниже порога». Статус ставить кнопками «В работу», «Сделано», «Не актуально». Если вверху красный или жёлтый баннер про срок ограничения, продлить его на странице «Ограничение в акциях».",
     "Нет карточек без статуса и нет баннера о сроке ограничения.",
     "Карточка вернулась после «Сделано»: причина не устранена, смотреть цену и расходы. Цены менять только после сверки с кабинетом Ozon."),
    ("Каждый день", TITLE,
     "На странице «Сегодня» найти карточки «Цена не покрывает общие расходы». В карточке указан разрыв в рублях. По каждой решить: поднять цену, вывести товар из акции или принять убыток осознанно и записать решение.",
     "Нет карточек этого правила без статуса.",
     "Карточка вернулась после «Сделано»: разрыв не закрыт. Цены менять только после сверки с кабинетом Ozon."),
    ("Каждый день", TITLE,
     "Если на странице «Сегодня» есть баннер об отменах по вине продавца за 14 дней, открыть список товаров и сверить остатки с кабинетом Ozon. Товар, которого нет, снять с продажи: обнулить остаток на складе «наличие дом».",
     "Нет баннера об отменах по вине продавца.",
     "Отмены по вине продавца влияют на рейтинг: сначала обнулить остаток отсутствующего товара, затем найти причину расхождения учёта."),
    ("Каждый день", "План действий", "Разобрать задачи сверху вниз, красные первыми. В колонке G поставить статус.",
     "Нет задач со статусом «Новая».",
     "Один товар в двух строках решать как одно действие. Цены менять только после сверки с кабинетом Ozon."),
    ("Каждый день", "ПУЛЬТ", "Прочитать блок «Что делать сегодня (деньги)»: цены ниже минимума, неликвид.",
     "Каждая строка либо выполнена, либо есть в «Плане действий».",
     "Автоматическое изменение цен отключено: цену меняет менеджер."),
    ("Каждый день", "🚀 ДАШБОРД", "Записать прибыль месяца и с начала года.",
     "Нет резкого падения к вчерашнему значению.",
     "Искать причину в «Юнит-сводке»."),
    ("Каждый день", "Юнит-сводка", "Для товаров с минусом сравнить текущую цену и колонку «МИН. ЦЕНА».",
     "Нет новых минусовых товаров.",
     "Решить по каждому: поднять цену, распродать или снять с продажи."),
    ("Каждый день", "Воронка", "Найти товары с показами и без заказов.",
     "Такие товары вынесены в задачи.",
     "Проверить фото, цену, название. Если данные старше 7 дней, сначала обновить аналитику."),
]
WEEKLY = [
    ("Понедельник", "Воронка",
     "1) Скачать в кабинете Ozon отчёт «Аналитика по товарам» за последние 30 дней (xlsx). 2) Загрузить файл в «Пульте»: раздел «Чат», боковая панель.",
     "Строка «Воронка и аналитика» в блоке свежести стала зелёной (данные не старше 7 дней).",
     "Строка осталась красной: файл не загрузился или в отчёте старый период. Проверьте даты отчёта и повторите загрузку."),
    ("Понедельник", "KPI", "Сравнить прогноз на конец месяца с планом.",
     "Отклонение понятно; первые дни месяца судить по прогнозу, а не по факту.", "Подправить план на листе «План»."),
    ("Понедельник", "Стратегии", "Посмотреть прогресс по четырём целям.", "Прогресс растёт неделя к неделе.",
     "Выбрать одну цель на неделю."),
    ("Понедельник", TITLE,
     "В «Пульте Ozon AI», страница «Акции Ozon»: прочитать акции и посмотреть товары, у которых вердикт «убыток» или акционная цена ниже ограничения. Проверить оба режима расходов: «План» и «Факт 2026».",
     "Нет товаров в акциях с убытком при фактических расходах.",
     "Убыток при фактических расходах: вывести товар из акции (сначала просмотр, потом запись с подтверждением). Режим «План» показывает результат оптимистичнее."),
    ("Понедельник", "Журнал изменений",
     "Посмотреть записи за неделю: что меняли в ценах и акциях и как изменились продажи через 7 дней.",
     "Каждое изменение цены или вывод из акции есть в журнале.",
     "Записи нет: изменение сделано мимо «Пульта» или журнал не записался (на странице «Пульта» было предупреждение). Внести вручную."),
    ("Понедельник", "Закупки", "Посмотреть, что закупать. «⛔» значит не закупать, пока цена ниже минимума.",
     "Нет закупок по товарам с «⛔».", "Сначала поднять цену, потом закупать."),
    ("Понедельник", "Прогноз", "Свериться с прогнозом продаж перед закупкой.", "Прогноз не старше суток.", "Старше суток: ежедневное обновление не отработало. Проверить VPN и последний лог в _logs."),
    ("Понедельник", "Деньги в товаре", "Выбрать 1–3 товара для распродажи.", "Список на неделю составлен.",
     "Распродажа по цене возврата денег."),
    ("Понедельник", "P&L", "Посмотреть EBITDA за месяц и год.",
     "Помнить: прибыль «Юнит-сводки» до общих расходов, EBITDA после них.", "EBITDA резко ниже прошлого месяца: проверить блок «Расходы по месяцам» в «НАСТРОЙКИ»."),
    ("Понедельник", "Возвраты", "Посмотреть товары с ростом возвратов.", "Нет всплесков.",
     "Проверить карточку и описание."),
    ("Понедельник", "Дебиторка / Выплаты", "Сверить ожидаемые выплаты с пришедшими.", "Выплаты пришли в срок.",
     "Сверить с кабинетом Ozon."),
    ("Понедельник", "ABC/XYZ", "Проверить, что товары класса A есть в наличии.", "У класса A нет «Нет в наличии».",
     "Пополнить в первую очередь."),
]
MONTHLY = [
    ("Раз в 25 дней", TITLE,
     "В «Пульте Ozon AI», страница «Ограничение в акциях»: нажать «Проверить сроки», затем продлить ограничение на 30 дней. Ozon отключает учёт ограничения через 30 дней после установки; баннер в «Сегодня» появляется за 7 дней до конца срока.",
     "Ближайший срок не раньше чем через 10 дней, неактивных товаров нет.",
     "Есть неактивные: py -m unitka.min_price_timer --apply --confirm RENEW-TIMER --reactivate. В логе должно быть: still inactive after readback: []."),
    ("После 8-го числа", TITLE, "Проверить в блоке свежести «Месячный отчёт о реализации».",
     "Есть отчёт за прошлый месяц.", "Если нет: py app\\sync_monthly.py --month ГГГГ-ММ."),
    ("После 8-го числа", "Юнит экономика", "Проверить маржу по товарам за месяц.", "Нет товаров с большим минусом.", "Большой минус: проверить цену, себестоимость и комиссию, решение записать в «План действий»."),
    ("После 8-го числа", "Налоги", "Сверить налог за месяц.", "Цифры совпадают с ожиданием.", "Цифры расходятся: проверить ставку и режим налога в «НАСТРОЙКИ»."),
    ("После 8-го числа", "Баланс", "Посмотреть баланс.", "Нет неожиданных скачков.", "Найти статью, давшую скачок (закупки, налоги, остатки), и сверить с блоком «Расходы по месяцам» в «НАСТРОЙКИ»."),
    ("После 8-го числа", "Оборотный капитал", "Посмотреть CCC, DIO, DSO.", "CCC не растёт.", "CCC растёт: сначала разобрать неликвид («Деньги в товаре»), потом сократить закупки."),
    ("После 8-го числа", "Сверка с Ozon", "Сравнить акт сверки с нашими данными.", "Расхождение нулевое или объяснено.", "Расхождение не объяснено: найти период и документ, пересверить с кабинетом Ozon."),
    ("После 8-го числа", "НАСТРОЙКИ", "Внести в блок «Расходы по месяцам» закупки, налоги, личные, персонал, административные, коммерческие и прочее за месяц; обновить налог и пороги.", "Заполнена строка месяца.",
     "Названия листов и ячеек не менять: их читают скрипты."),
    ("После 8-го числа", "План", "Задать план на следующий месяц.", "План введён.", "Плана нет: KPI не покажет отклонение. Ввести план на листе «План»."),
    ("После 8-го числа", "Сезонность", "Учесть сезонность при закупках.", "Индексы просмотрены.", "Индекс выше 1: спрос выше среднего, закупить заранее. Ниже 1: не копить остаток."),
]
SECTIONS = [("ЕЖЕДНЕВНО (15 минут)", DAILY), ("ЕЖЕНЕДЕЛЬНО (понедельник)", WEEKLY), ("ЕЖЕМЕСЯЧНО", MONTHLY)]


def _pad(row, n=N_COLS):
    return list(row) + [""] * (n - len(row))


def freshness_rows(items: list[dict]) -> list[list]:
    rows = [_pad(["Источник", "Статус", "Данные по", "Загружено", "Комментарий"])]
    for it in items:
        period = (it["period_from"] + " – " + it["period_to"]) if it["period_from"] else it["period_to"]
        rows.append(_pad([it["name"], freshness.STATUS_TEXT[it["status"]], period or it["age"],
                          it["loaded_at"], (it["age"] + ". " + it["note"]).strip(". ").strip()]))
    return rows


def verdict(items: list[dict]) -> str:
    bad = [it for it in items if it["status"] in (freshness.STALE, freshness.OLD)]
    if not bad:
        return "✅ Данные свежие. Переходите к ежедневным шагам."
    manual = [it["name"].replace(" (вручную)", "") for it in bad if it["mode"] == "вручную"]
    auto = [it["name"] for it in bad if it["mode"] != "вручную"]
    parts = []
    if manual:
        parts.append("обновить вручную: " + "; ".join(manual) + " (как — в разделе «ЕЖЕНЕДЕЛЬНО»)")
    if auto:
        parts.append("не обновилось само: " + "; ".join(auto) + " — проверить ежедневный запуск")
    return "▶ Требует внимания (%d): %s." % (len(bad), " | ".join(parts))


def top_block(items: list[dict], now: datetime, last_ok: str) -> list[list]:
    rows = [
        _pad(["ЧЕК-ЛИСТ МЕНЕДЖЕРА"]),
        _pad(["Обновлено: %s · последний успешный запуск: %s" % (now.strftime("%d.%m.%Y %H:%M"), last_ok)]),
        _pad(["Идите сверху вниз. Отметьте галочку, когда шаг выполнен. Ссылки в колонке «Лист» открывают нужную вкладку."]),
        _pad([verdict(items)]),
        _pad(["СВЕЖЕСТЬ ДАННЫХ"]),
    ]
    rows += freshness_rows(items)          # первая строка этого блока - заголовок таблицы (строка 6)
    return rows


def checklist_rows(sheet_ids: dict, sep: str = ",") -> tuple[list[list], list[int], list[int]]:
    """Возвращает (строки, номера строк-разделов, номера строк-шагов), номера 0-based внутри блока."""
    rows, sections, steps = [], [], []
    for name, items in SECTIONS:
        sections.append(len(rows))
        rows.append(_pad([name]))
        rows.append(_pad(["Когда", "Лист", "Что сделать", "Как понять, что всё в порядке", "Если не так", "Готово"]))
        for when, sheet, todo, ok, bad in items:
            gid = sheet_ids.get(sheet)
            link = '=HYPERLINK("#gid=%d"%s"%s")' % (gid, sep, sheet) if gid is not None and sheet != TITLE else sheet
            steps.append(len(rows))
            rows.append([when, link, todo, ok, bad, False])
        rows.append(_pad([]))
    return rows, sections, steps


def _text_dates(rows: list[list]) -> list[list]:
    out = []
    for i, r in enumerate(rows):
        r = list(r)
        if i >= FRESH_FIRST_ROW:
            for c in (2, 3):
                if r[c]:
                    r[c] = "'" + str(r[c])
        out.append(r)
    return out


def _open_db_readonly():
    from . import config
    uri = Path(config.DB_PATH).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _last_ok_text():
    from . import config
    p = Path(config.PROJECT) / "_logs" / "last_update_ok.txt"
    try:
        return datetime.fromtimestamp(p.stat().st_mtime).strftime("%d.%m.%Y %H:%M")
    except OSError:
        return "нет данных"


def _rgb(r, g, b):
    return {"red": r, "green": g, "blue": b}


def format_requests(sheet_id: int, n_top: int, sections: list[int], steps: list[int], offset: int) -> list[dict]:
    def rng(r0, r1, c0=0, c1=N_COLS):
        return {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}
    reqs = [{"unmergeCells": {"range": {"sheetId": sheet_id}}},
            {"updateCells": {"range": {"sheetId": sheet_id}, "fields": "userEnteredFormat,dataValidation"}},
            {"repeatCell": {"range": {"sheetId": sheet_id}, "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP", "verticalAlignment": "TOP"}},
                            "fields": "userEnteredFormat(wrapStrategy,verticalAlignment)"}}]
    for i, w in enumerate([210, 190, 380, 280, 330, 70]):
        reqs.append({"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                                   "properties": {"pixelSize": w}, "fields": "pixelSize"}})
    reqs.append({"repeatCell": {"range": rng(0, 1), "cell": {"userEnteredFormat": {"textFormat": {"bold": True, "fontSize": 16}}},
                                "fields": "userEnteredFormat.textFormat"}})
    for r in range(4):
        reqs.append({"mergeCells": {"range": rng(r, r + 1), "mergeType": "MERGE_ALL"}})
    reqs.append({"repeatCell": {"range": rng(3, 4), "cell": {"userEnteredFormat": {
        "textFormat": {"bold": True}, "backgroundColor": _rgb(1.0, 0.95, 0.8)}},
        "fields": "userEnteredFormat(textFormat,backgroundColor)"}})
    for r in (4, FRESH_FIRST_ROW - 1):        # «СВЕЖЕСТЬ ДАННЫХ» и заголовок таблицы
        reqs.append({"repeatCell": {"range": rng(r, r + 1), "cell": {"userEnteredFormat": {
            "textFormat": {"bold": True}, "backgroundColor": _rgb(0.9, 0.9, 0.9)}},
            "fields": "userEnteredFormat(textFormat,backgroundColor)"}})
    reqs.append({"repeatCell": {"range": rng(FRESH_FIRST_ROW - 1, n_top, 0, 5),
                                "cell": {"userEnteredFormat": {"horizontalAlignment": "LEFT"}},
                                "fields": "userEnteredFormat.horizontalAlignment"}})
    for s in sections:
        reqs.append({"mergeCells": {"range": rng(offset + s, offset + s + 1), "mergeType": "MERGE_ALL"}})
        reqs.append({"repeatCell": {"range": rng(offset + s, offset + s + 1), "cell": {"userEnteredFormat": {
            "textFormat": {"bold": True, "foregroundColor": _rgb(1, 1, 1)}, "backgroundColor": _rgb(0.18, 0.33, 0.59)}},
            "fields": "userEnteredFormat(textFormat,backgroundColor)"}})
        reqs.append({"repeatCell": {"range": rng(offset + s + 1, offset + s + 2), "cell": {"userEnteredFormat": {
            "textFormat": {"bold": True}, "backgroundColor": _rgb(0.9, 0.9, 0.9)}},
            "fields": "userEnteredFormat(textFormat,backgroundColor)"}})
    for st in steps:
        reqs.append({"setDataValidation": {"range": rng(offset + st, offset + st + 1, 5, 6),
                                           "rule": {"condition": {"type": "BOOLEAN"}, "strict": True}}})
    reqs.append({"updateSheetProperties": {"properties": {"sheetId": sheet_id, "index": 0, "tabColorStyle": {"rgbColor": _rgb(1.0, 0.84, 0.0)}},
                                           "fields": "index,tabColorStyle"}})
    return reqs


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Лист ЧЕК-ЛИСТ")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()

    conn = _open_db_readonly()
    try:
        items = freshness.collect(conn)
    finally:
        conn.close()
    now = datetime.now()
    top = top_block(items, now, _last_ok_text())

    if args.dry_run:
        rows, _, _ = checklist_rows({})
        for r in top + [_pad([])] + rows:
            print(" | ".join(str(c) for c in r if c != ""))
        print("\nРежим просмотра: в таблицу ничего не записано.")
        return 0

    top = _text_dates(top)
    import gspread
    from google.oauth2.service_account import Credentials
    from . import config
    client = gspread.authorize(Credentials.from_service_account_file(str(config.CREDENTIALS), scopes=SCOPES))
    client.set_timeout((10, 60))
    sh = client.open_by_key(config.SHEET_ID)
    ids = {w.title: w.id for w in sh.worksheets()}
    exists = TITLE in ids

    if exists and not args.rebuild:
        ws = sh.worksheet(TITLE)
        ws.update(values=top, range_name="A1", value_input_option="USER_ENTERED")
        print("Блок свежести обновлён (%d источников). Галочки не тронуты." % len(items))
        return 0
    if args.refresh and not exists:
        print("Листа ЧЕК-ЛИСТ нет: запустите без --refresh.")
        return 1

    if exists:
        ws = sh.worksheet(TITLE)
        ws.clear()
    else:
        ws = sh.add_worksheet(title=TITLE, rows=120, cols=N_COLS, index=0)
    rows, sections, steps = checklist_rows(ids, sep=";")
    body = top + [_pad([])] + rows
    offset = len(top) + 1
    if ws.row_count < len(body) + 5:
        ws.resize(rows=len(body) + 5, cols=N_COLS)
    ws.update(values=body, range_name="A1", value_input_option="USER_ENTERED")
    sh.batch_update({"requests": format_requests(ws.id, len(top), sections, steps, offset)})
    print("Лист ЧЕК-ЛИСТ создан первым: %d строк." % len(body))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
