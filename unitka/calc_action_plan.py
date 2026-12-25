"""unitka/calc_action_plan.py — Умный план действий на основе rules.py.

    py -m unitka.calc_action_plan            пересчитать и записать лист «План действий»
    py -m unitka.calc_action_plan --local    только посчитать и напечатать, без Google Sheets

Цифры паспорта SKU берутся из unit_core (тот же расчёт, что в «Юнит-сводке» и Пульте):
минимальная цена — «в ноль» с комиссией, логистикой и налогом; маржа — после расходов Ozon.

Лист: строки одного товара идут подряд, товары с самой тяжёлой проблемой — выше; справа от скрытой
колонки H добавлены «Остаток, шт.», «Продано за 14 дн.» и «Вид оценки»; в колонке G выпадающий список статусов.
"""
import argparse
from datetime import date, timedelta
from . import rules, unit_core

SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
SHEET_TITLE = "План действий"
N_COLS = 11                     # A:G видит менеджер, H — служебный rule_id (скрыт), I:K — остаток, продажи, вид оценки
DATA_START_ROW = 3              # индекс первой строки данных (после заголовка, шапки и пустой строки)
STATUS_NEW = "🆕 Новая"
STATUS_CHOICES = [STATUS_NEW, "🔧 В работе", "✅ Сделано", "🚫 Не актуально"]
HEADER = ["Срочность", "Артикул", "SKU", "Проблема", "Что делать", "Эффект, ₽", "Статус", "rule_id",
          "Остаток, шт.", "Продано за 14 дн.", "Вид оценки"]
# Суммы разных видов складывать нельзя: у них разный смысл.
KIND_LABEL = {
    "negative_margin": "убыток за 30 дней",
    "price_below_min": "ценовой разрыв на остатке, не убыток",
    "price_below_full": "разрыв до общих расходов на остатке, не убыток",
    "out_of_stock": "упущенная выручка, оценка",
    "dead_stock": "капитал в товаре, не убыток",
}
SEVERITY_BG = {1: (1.0, 0.89, 0.89), 2: (1.0, 0.97, 0.84), 3: (0.9, 0.97, 0.9)}

# Старые строки листа (до колонки H): правило определяем по началу текста проблемы
_LEGACY_PREFIX = (
    ("Цена", "price_below_min"), ("Нет в наличии", "out_of_stock"),
    ("Неликвид", "dead_stock"), ("Маржинальность", "negative_margin"),
)


LEGEND = (
    "Как читать: 🔴 — делать первым, 🟡 — важно, 🟢 — информация. "
    "Задачи по одному товару стоят подряд. "
    "«Эффект, ₽» — оценка разных видов (разрыв цены, замороженные деньги, упущенная выручка, убыток): "
    "не складывайте, смотрите колонку «Вид оценки». Статус выбирайте из списка в колонке G."
)


def _legacy_rule(problem: str) -> str:
    for prefix, rule_id in _LEGACY_PREFIX:
        if str(problem).startswith(prefix):
            return rule_id
    return ""


def _last_sale_dates(cur) -> dict:
    """Дата последней продажи по SKU: максимум из начислений, отправлений и реализации."""
    out = {}
    queries = (
        "SELECT sku, MAX(substr(date,1,10)) FROM accruals "
        "WHERE accrued_category = 'POSTING' AND COALESCE(sale_price,0) > 0 GROUP BY sku",
        "SELECT sku, MAX(substr(date,1,10)) FROM postings_daily "
        "WHERE COALESCE(is_cancelled,0) = 0 GROUP BY sku",
        "SELECT sku, MAX(substr(date,1,10)) FROM realization_daily "
        "WHERE is_return = 0 GROUP BY sku",
    )
    for sql in queries:
        try:
            cur.execute(sql)
        except Exception:  # noqa: BLE001 — таблицы может не быть в новой базе
            continue
        for sku, d in cur.fetchall():
            if sku in (None, "") or not d:
                continue
            key = str(sku)
            if d > out.get(key, ""):
                out[key] = d
    return out


def _first_stock_dates(cur) -> dict:
    """Первая дата, когда товар появился в остатках (для товаров без единой продажи)."""
    try:
        cur.execute("SELECT sku, MIN(date) FROM stock_daily WHERE fbo_present + fbs_present > 0 GROUP BY sku")
        return {str(sku): d for sku, d in cur.fetchall() if d}
    except Exception:  # noqa: BLE001
        return {}


def _days_since(iso: str, today: date) -> int:
    try:
        return max(0, (today - date.fromisoformat(iso[:10])).days)
    except (TypeError, ValueError):
        return 0


def _calendar_window(today: date, days: int) -> tuple[str, str]:
    """Exactly N calendar dates including today; the end is exclusive.

    The current date can be incomplete. This is not an as-of inventory backtest.
    """
    if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
        raise ValueError("days must be a positive integer")
    return ((today - timedelta(days=days - 1)).isoformat(),
            (today + timedelta(days=1)).isoformat())


def collect_sku_data(cur, tax=None, unit=None, today=None):
    """Собирает паспорта всех активных SKU для проверки правилами.

    tax  — finance_core.tax_settings(sh), unit — settings.unit_params(sh); без них — значения по умолчанию.
    today — дата расчёта (по умолчанию сегодня); нужна для проверки на старой копии базы.

    Поля паспорта:
        price          текущая цена из current_prices (цена с акциями продавца, иначе обычная)
        min_price      мин. цена «в ноль» (unit_core.min_prices → min_direct): себестоимость,
                       комиссия по тарифу, логистика на штуку, эквайринг, налог
        margin_pct     маржа за 30 дней ПОСЛЕ комиссии и услуг Ozon и себестоимости, % от дохода
                       (без общих расходов магазина — реклама и подписки не привязаны к SKU)
        revenue_30d    доход за 30 дней (как в P&L: цена + баллы + софинансирование)
        sold_14d       доставлено штук за 14 дней (факт, а не «половина от 30 дней»)
        days_no_sales  дней с последней продажи; если продаж не было — с первого появления на складе
    """
    today = today or date.today()
    d30, tomorrow = _calendar_window(today, 30)
    d14, _ = _calendar_window(today, 14)

    # 1. Мин. цены и текущие цены — по экономике с начала года (как в «Юнит-сводке»)
    eco_year = unit_core.sku_economics(cur, f"{today.year}-01-01", tomorrow)
    mins = unit_core.min_prices(cur, eco_year, tax, unit)

    # 2. Маржа за 30 дней и продажи за 14 дней — тот же расчёт на коротком периоде
    eco_30 = unit_core.sku_economics(cur, d30, tomorrow)["skus"]
    eco_14 = unit_core.sku_economics(cur, d14, tomorrow)["skus"]

    last_sale = _last_sale_dates(cur)
    first_stock = _first_stock_dates(cur)

    result = []
    for sku, y in eco_year["skus"].items():
        s30 = eco_30.get(sku)
        stock = int(y.get("stock") or 0)
        delivered_30 = (s30 or {}).get("delivered", 0)
        if stock <= 0 and delivered_30 <= 0:
            continue                                    # не на складе и не продавался за 30 дней
        m = mins.get(sku, {})
        key = str(sku)
        revenue = (s30 or {}).get("income", 0.0)
        cost = y.get("cost_unit", 0.0)
        # Маржу считаем только там, где известна себестоимость: без неё получится «фейковая прибыль»
        margin_pct = (s30["direct_profit"] / revenue * 100) if s30 and revenue > 0 and cost > 0 else 0.0
        price = m.get("price") or 0.0
        avg_price = (revenue / delivered_30) if delivered_30 > 0 and revenue > 0 else price
        ref = last_sale.get(key) or first_stock.get(key)
        result.append({
            "sku": key,
            "offer_id": y.get("offer_id") or "",
            "stock": stock,
            "cost": cost,
            "price": price,
            "min_price": m.get("min_direct") or 0.0,
            "min_price_full": m.get("min_full") or 0.0,
            "target_price": m.get("target") or 0.0,
            "revenue_30d": revenue,
            "margin_pct": margin_pct,
            "sold_14d": int(round((eco_14.get(sku) or {}).get("delivered", 0))),
            "avg_price": avg_price,
            "days_no_sales": _days_since(ref, today) if ref else 0,
        })
    return result


def build_tasks_and_passports(cur, tax=None, unit=None, thresholds=None, today=None):
    """Паспорта SKU → правила → (задачи по деньгам, паспорта по SKU). Только читает БД."""
    rules.set_thresholds(thresholds)
    passports = collect_sku_data(cur, tax, unit, today)
    all_tasks = []
    for sku_data in passports:
        all_tasks.extend(rules.evaluate_sku(sku_data))
    all_tasks.sort(key=lambda t: t.money_impact, reverse=True)
    return all_tasks, {str(p["sku"]): p for p in passports}


def build_tasks(cur, tax=None, unit=None, thresholds=None, today=None):
    """Паспорта SKU → правила → задачи, отсортированные по деньгам. Только читает БД."""
    return build_tasks_and_passports(cur, tax, unit, thresholds, today)[0]


# Приоритет вида задачи среди 🟡: сначала упущенные продажи, затем цена, затем неликвид.
KIND_TIER = {"out_of_stock": 1, "price_below_min": 2, "price_below_full": 2, "dead_stock": 3}


def order_tasks(tasks):
    """Порядок листа: товары с самой тяжёлой проблемой выше; строки одного товара подряд.

    Внутри товара: срочность, вид (для ВАЖНО), затем сумма. Между товарами: худшая срочность,
    затем вид (для ВАЖНО: упущенные продажи, цена, неликвид), затем наибольшая сумма среди задач этого вида.
    """
    groups = {}
    for t in tasks:
        groups.setdefault(str(t.sku), []).append(t)

    def tier(task):
        return KIND_TIER.get(task.rule_id, 9) if task.severity == 2 else 0

    def group_key(item):
        sku, items = item
        worst = min(x.severity for x in items)
        top = [x for x in items if x.severity == worst]
        best = min(tier(x) for x in top)
        # сумма берётся только из задач одного вида: оценки разных видов не смешиваем
        lead = [x for x in top if tier(x) == best]
        return (worst, best, -max(x.money_impact for x in lead), sku)

    out = []
    for _, items in sorted(groups.items(), key=group_key):
        out.extend(sorted(items, key=lambda x: (x.severity, tier(x), -x.money_impact)))
    return out


def severity_label(severity: int) -> str:
    return "🔴 КРИТИЧНО" if severity == 1 else ("🟡 ВАЖНО" if severity == 2 else "🟢 ИНФО")


def task_row(t, status, passport=None):
    p = passport or {}
    stock = p.get("stock")
    sold = p.get("sold_14d")
    return [
        severity_label(t.severity), t.offer_id, t.sku, t.problem, t.action,
        round(t.money_impact, 2), status, t.rule_id,
        "" if stock is None else int(stock), "" if sold is None else int(sold),
        KIND_LABEL.get(t.rule_id, "оценка"),
    ]


def data_format_requests(sheet_id, row_count, severities, skus=None):
    """Сброс старой раскраски/списков в зоне данных и новая раскраска по срочности + список статусов."""
    def rng(r0, r1, c0=0, c1=N_COLS):
        return {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1,
                "startColumnIndex": c0, "endColumnIndex": c1}

    end = max(row_count, DATA_START_ROW + len(severities))
    reqs = [
        {"repeatCell": {"range": rng(DATA_START_ROW, end), "cell": {},
                        "fields": "userEnteredFormat.backgroundColor"}},
        {"setDataValidation": {"range": rng(DATA_START_ROW, end, 6, 7)}},
    ]
    for i, sev in enumerate(severities):
        r, g, b = SEVERITY_BG.get(sev, SEVERITY_BG[3])
        reqs.append({"repeatCell": {
            "range": rng(DATA_START_ROW + i, DATA_START_ROW + i + 1),
            "cell": {"userEnteredFormat": {"backgroundColor": {"red": r, "green": g, "blue": b}}},
            "fields": "userEnteredFormat.backgroundColor"}})
    if severities:
        reqs.append({"setDataValidation": {
            "range": rng(DATA_START_ROW, DATA_START_ROW + len(severities), 6, 7),
            "rule": {"condition": {"type": "ONE_OF_LIST",
                                   "values": [{"userEnteredValue": s} for s in STATUS_CHOICES]},
                     "showCustomUi": True, "strict": False}}})
    reqs.append({"updateSheetProperties": {
        "properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": 2}},
        "fields": "gridProperties.frozenRowCount"}})
    reqs.append({"repeatCell": {"range": rng(DATA_START_ROW, end, 3, 5),
                 "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP", "verticalAlignment": "TOP"}},
                 "fields": "userEnteredFormat(wrapStrategy,verticalAlignment)"}})
    reqs.append({"repeatCell": {"range": rng(DATA_START_ROW, end, 5, 6),
                 "cell": {"userEnteredFormat": {"numberFormat": {"type": "NUMBER", "pattern": "#,##0"}}},
                 "fields": "userEnteredFormat.numberFormat"}})
    reqs.append({"mergeCells": {"range": rng(0, 1, 0, 7), "mergeType": "MERGE_ALL"}})
    for col, width in ((1, 150), (8, 100), (9, 120), (10, 260)):
        reqs.append({"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": col, "endIndex": col + 1},
            "properties": {"pixelSize": width}, "fields": "pixelSize"}})
    reqs.append({"repeatCell": {"range": rng(DATA_START_ROW, end, 0, N_COLS),
                 "cell": {"userEnteredFormat": {"verticalAlignment": "TOP"}},
                 "fields": "userEnteredFormat.verticalAlignment"}})
    for c0, c1, align in ((1, 3, "LEFT"), (8, 10, "CENTER")):
        reqs.append({"repeatCell": {"range": rng(DATA_START_ROW, end, c0, c1),
                     "cell": {"userEnteredFormat": {"horizontalAlignment": align}},
                     "fields": "userEnteredFormat.horizontalAlignment"}})
    reqs.append({"updateBorders": {"range": rng(DATA_START_ROW, end),
                 "top": {"style": "NONE"}, "innerHorizontal": {"style": "NONE"}}})
    if skus:
        for i in range(1, min(len(skus), len(severities))):
            if skus[i] != skus[i - 1]:
                reqs.append({"updateBorders": {
                    "range": rng(DATA_START_ROW + i, DATA_START_ROW + i + 1),
                    "top": {"style": "SOLID", "color": {"red": 0.6, "green": 0.6, "blue": 0.6}}}})
    reqs.append({"mergeCells": {"range": rng(2, 3, 0, N_COLS), "mergeType": "MERGE_ALL"}})
    reqs.append({"repeatCell": {"range": rng(2, 3, 0, N_COLS),
                 "cell": {"userEnteredFormat": {
                     "wrapStrategy": "WRAP", "verticalAlignment": "MIDDLE",
                     "textFormat": {"italic": True, "fontSize": 9,
                                    "foregroundColor": {"red": 0.35, "green": 0.35, "blue": 0.35}}}},
                 "fields": "userEnteredFormat(wrapStrategy,verticalAlignment,textFormat)"}})
    reqs.append({"updateDimensionProperties": {
        "range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": 2, "endIndex": 3},
        "properties": {"pixelSize": 30}, "fields": "pixelSize"}})
    return reqs


STATUS_KEEP_DAYS = 30
ARCHIVE_TITLE = "_статусы_плана"


def resolve_statuses(on_sheet: dict, archive: dict, task_keys, today: date, keep_days: int = STATUS_KEEP_DAYS):
    """Статус берётся со старого листа; если задачи там не было, берётся свежий статус из архива.

    Возвращает (статусы для задач, обновлённый архив). Ручной сброс на «Новая» главнее архива.
    """
    def fresh(item):
        try:
            return (today - date.fromisoformat(item[1])).days <= keep_days
        except (TypeError, ValueError, IndexError):
            return False

    resolved = {}
    new_archive = {k: v for k, v in archive.items() if fresh(v)}
    for key in task_keys:
        if key in on_sheet:
            resolved[key] = on_sheet[key] or STATUS_NEW
        elif key in new_archive:
            resolved[key] = new_archive[key][0]
    for key, status in on_sheet.items():
        if status and status != STATUS_NEW:
            new_archive[key] = (status, today.isoformat())
        else:
            new_archive.pop(key, None)
    return resolved, new_archive


def load_status_archive(sh) -> dict:
    import gspread
    try:
        rows = sh.worksheet(ARCHIVE_TITLE).get_all_values()
    except gspread.WorksheetNotFound:
        return {}
    except Exception as exc:
        print(f"Архив статусов не прочитан: {exc}")
        return {}
    return {r[0]: (r[1], r[2]) for r in rows[1:] if len(r) >= 3 and r[0] and r[1]}


def save_status_archive(sh, archive: dict) -> None:
    import gspread
    try:
        data = [["key", "status", "last_seen"]] + [[k, v[0], v[1]] for k, v in sorted(archive.items())]
        try:
            ws = sh.worksheet(ARCHIVE_TITLE)
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=ARCHIVE_TITLE, rows=max(100, len(data) + 20), cols=3)
        if ws.row_count < len(data):
            ws.resize(rows=len(data) + 20)
        ws.clear()
        ws.update(values=data, range_name="A1", value_input_option="RAW")
        try:
            ws.hide()
        except Exception:
            pass
    except Exception as exc:
        print(f"Архив статусов не сохранён: {exc}")


def main():
    ap = argparse.ArgumentParser(description="Умный план действий")
    ap.add_argument("--local", action="store_true", help="без Google Sheets: посчитать и напечатать")
    args = ap.parse_args()

    from .db import connect
    conn = connect()
    cur = conn.cursor()

    if args.local:
        all_tasks, passports = build_tasks_and_passports(cur)
        conn.close()
        for t in order_tasks(all_tasks):
            p = passports.get(str(t.sku), {})
            print(f"{severity_label(t.severity)} | {t.offer_id or t.sku} | ост. {p.get('stock', '?')} | "
                  f"{t.problem} | {t.action} | {t.money_impact:,.0f} ₽ ({KIND_LABEL.get(t.rule_id, 'оценка')})")
        print(f"Найдено проблем: {len(all_tasks)}, сумма: {sum(t.money_impact for t in all_tasks):,.0f} ₽ "
              f"(--local, лист не обновлялся; суммы разных видов не складываются)")
        return

    # Настройки с листа «НАСТРОЙКИ»: налог, целевая маржа, пороги правил
    import gspread
    from google.oauth2.service_account import Credentials
    from . import config, settings
    from .finance_core import tax_settings
    creds = Credentials.from_service_account_file(str(config.CREDENTIALS), scopes=SCOPES)
    client = gspread.authorize(creds)
    sh = client.open_by_key(config.SHEET_ID)
    try:
        grid = settings.read_grid(sh)
        unit, thresholds = settings.unit_params(grid=grid), settings.rule_params(grid=grid)
    except Exception as exc:  # noqa: BLE001
        print(f"НАСТРОЙКИ не прочитаны ({exc}) — пороги по умолчанию")
        unit, thresholds = None, None

    print("Сбор данных по SKU и проверка правил...")
    all_tasks, passports = build_tasks_and_passports(cur, tax_settings(sh), unit, thresholds)
    all_tasks = order_tasks(all_tasks)
    conn.close()

    # Читаем старые статусы, чтобы не потерять их при перезаписи.
    # Ключ — правило + SKU (колонка H), а не текст проблемы: текст меняется вместе с ценой,
    # и статус «в работе» раньше сбрасывался при изменении цены на рубль.
    existing_statuses = {}
    try:
        ws_old = sh.worksheet(SHEET_TITLE)
        old_data = ws_old.get_all_values()
        for row in old_data[DATA_START_ROW:]:
            if len(row) >= 7 and row[2]:
                rule_id = (row[7] if len(row) >= 8 else "") or _legacy_rule(row[3])
                if rule_id:
                    existing_statuses[f"{rule_id}_{row[2]}"] = row[6]   # G — Статус
    except gspread.WorksheetNotFound:
        pass

    task_keys = {f"{t.rule_id}_{t.sku}" for t in all_tasks}
    resolved_statuses, status_archive = resolve_statuses(
        existing_statuses, load_status_archive(sh), task_keys, date.today())

    try:
        ws = sh.worksheet(SHEET_TITLE)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=SHEET_TITLE, rows=200, cols=N_COLS)

    now_str = date.today().strftime("%Y-%m-%d")
    rows = [
        [f"УМНЫЙ ПЛАН ДЕЙСТВИЙ — {now_str}"],
        HEADER,
        [LEGEND]
    ]

    for t in all_tasks:
        status = resolved_statuses.get(f"{t.rule_id}_{t.sku}") or STATUS_NEW
        rows.append(task_row(t, status, passports.get(str(t.sku))))

    # Лист мог быть создан на 7 колонок и 200 строк — расширяем, иначе запись упадёт
    if ws.col_count < N_COLS or ws.row_count < len(rows):
        ws.resize(rows=max(ws.row_count, len(rows) + 20), cols=max(ws.col_count, N_COLS))

    ws.clear()
    ws.update(values=rows, range_name="A1", value_input_option="USER_ENTERED")

    # Форматирование
    reqs = [
        {"repeatCell": {"range": {"sheetId": ws.id, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": N_COLS},
         "cell": {"userEnteredFormat": {"backgroundColor": {"red": 0.18, "green": 0.33, "blue": 0.59}, "horizontalAlignment": "CENTER", "textFormat": {"bold": True, "fontSize": 14, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}}},
         "fields": "userEnteredFormat"}},
        {"repeatCell": {"range": {"sheetId": ws.id, "startRowIndex": 1, "endRowIndex": 2, "startColumnIndex": 0, "endColumnIndex": N_COLS},
         "cell": {"userEnteredFormat": {"textFormat": {"bold": True}, "backgroundColor": {"red": 0.9, "green": 0.9, "blue": 0.9}}},
         "fields": "userEnteredFormat"}},
        {"updateDimensionProperties": {"range": {"sheetId": ws.id, "dimension": "COLUMNS", "startIndex": 3, "endIndex": 5}, "properties": {"pixelSize": 300}, "fields": "pixelSize"}},
        {"updateDimensionProperties": {"range": {"sheetId": ws.id, "dimension": "COLUMNS", "startIndex": 7, "endIndex": 8}, "properties": {"hiddenByUser": True}, "fields": "hiddenByUser"}}
    ]
    reqs += data_format_requests(ws.id, ws.row_count, [t.severity for t in all_tasks],
                                 [str(t.sku) for t in all_tasks])
    sh.batch_update({"requests": reqs})
    save_status_archive(sh, status_archive)

    print(f"УСПЕХ! Найдено проблем: {len(all_tasks)}")
    print(f"Сумма оценок: {sum(t.money_impact for t in all_tasks):,.0f} ₽ (разные виды, не складывать)")
    print("Лист 'План действий' обновлен (статусы сохранены).")

if __name__ == "__main__":
    main()
