"""Пульт: страница «Базовая цена». Карточка SKU и просмотр массового обновления. Только чтение."""
from __future__ import annotations

import time
from datetime import date, timedelta

from . import base_price_apply, base_price_plan, price_card

DEFAULT_MARGIN = 15.0
ACTIONS = {"raise": "Поднять", "lower": "Снизить", "keep": "Оставить",
           "manual": "Решение менеджера", "skip": "Пропущено"}


def build_items(eco, floors):
    """{артикул: {eco, rec}} только для SKU с артикулом и расчётом по мин. цене."""
    items = {}
    for sku, s in eco["skus"].items():
        offer, rec = s.get("offer_id"), floors.get(sku)
        if not offer or not rec:
            continue
        items[str(offer)] = {
            "eco": {"offer_id": str(offer), "cost_unit": float(s.get("cost_unit") or 0.0),
                    "stock": int(s.get("stock") or 0), "units": float(s.get("units") or 0.0)},
            "rec": {k: rec.get(k) for k in ("fixed_unit", "rates_pct", "commission_pct", "price",
                                            "status", "min_direct", "basis")},
        }
    return items


def find_offers(offers, query):
    """Артикулы, содержащие запрос без учёта регистра; точное совпадение идёт первым."""
    q = query.strip().lower()
    if not q:
        return []
    hits = sorted(o for o in offers if q in o.lower())
    exact = [o for o in hits if o.lower() == q]
    return exact + [o for o in hits if o not in exact]


def load_data(config):
    import gspread
    from google.oauth2.service_account import Credentials
    from . import settings, unit_core
    from .finance_core import tax_settings
    from .readonly_db import open_readonly

    creds = Credentials.from_service_account_file(
        str(config.CREDENTIALS), scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    import time
    client = gspread.authorize(creds)
    client.set_timeout((30, 90))
    sheet = grid = None
    for attempt in range(4):
        try:
            sheet = client.open_by_key(config.SHEET_ID)
            grid = settings.read_grid(sheet)
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))
    today = date.today()
    conn = open_readonly()
    try:
        cur = conn.cursor()
        eco = unit_core.sku_economics(cur, f"{today.year}-01-01", (today + timedelta(days=1)).isoformat())
        floors = unit_core.min_prices(cur, eco, tax_settings(sheet), settings.unit_params(grid=grid))
    finally:
        conn.close()
    params = eco["totals"]["price_params"]
    return {"items": build_items(eco, floors), "overhead": float(params["overhead_pct"]),
            "base": price_card.base_margin(grid=grid), "fetched": params.get("prices_fetched_at") or "",
            "other_pct": float(params["other_pct"]) + float(params["tax_pct"]),
            "floor": params.get("floor_margin_pct")}


def live_price(st, offer, db_price):
    """Цена из Ozon (кэш в сессии 5 минут); при ошибке цена из базы."""
    cache = st.session_state.setdefault("bp_prices", {})
    hit = cache.get(offer)
    if hit and time.time() - hit[0] < 300:
        return hit[1], hit[2]
    try:
        from .auto_repricer import get_real_prices
        from .ozon_client import OzonClient
        price = get_real_prices(OzonClient(), [offer]).get(offer)
    except Exception:
        price = None
    value, source = (float(price), "из Ozon сейчас") if price else (float(db_price or 0.0), "из базы")
    cache[offer] = (time.time(), value, source)
    return value, source


def live_commission(st, offer):
    """Комиссия Ozon по товару, % (максимум из FBO и FBS); None, если Ozon не ответил."""
    cache = st.session_state.setdefault("bp_comm", {})
    hit = cache.get(offer)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    value = None
    try:
        from .ozon_client import OzonClient
        data = OzonClient()._post("/v5/product/info/prices",
                                  {"filter": {"offer_id": [offer]}, "limit": 1, "cursor": ""})
        for item in data.get("items") or []:
            if item.get("offer_id") == offer:
                comm = item.get("commissions") or {}
                found = [float(comm[k]) for k in ("sales_percent_fbo", "sales_percent_fbs") if comm.get(k) is not None]
                value = max(found) if found else None
    except Exception:
        value = None
    cache[offer] = (time.time(), value)
    return value


def fetch_live(offers):
    """Цены, комиссии и индекс цены всех артикулов из Ozon (читает полностью или падает)."""
    from .auto_repricer import _read_chunk
    from .ozon_client import OzonClient

    client = OzonClient()
    live = {}
    for start in range(0, len(offers), 1000):
        live.update(base_price_plan.live_values(_read_chunk(client, offers[start:start + 1000])))
    return live


def build_plan(data, live, margin, manual_gap):
    rows = []
    for offer in sorted(data["items"]):
        item = data["items"][offer]
        if offer not in live:
            row = base_price_plan._row(offer, 0.0, base_price_plan.SKIP, "нет в ответе Ozon")
        else:
            row = base_price_plan.plan_row(offer, item["eco"], item["rec"], data["overhead"],
                                           live[offer], margin, manual_gap)
        row["stock"], row["units"] = item["eco"]["stock"], item["eco"]["units"]
        rows.append(row)
    order = list(ACTIONS)
    rows.sort(key=lambda r: (order.index(r["action"]), -r["stock"], r["offer_id"]))
    return rows


def money(value):
    return f"{value:,.0f} ₽".replace(",", " ")


def render_bulk(data):
    from collections import Counter

    import pandas as pd
    import streamlit as st

    st.subheader("Массовое обновление: просмотр")
    st.caption("Только расчёт: цены и комиссии читаются из Ozon, в Ozon ничего не записывается.")
    base = data["base"]
    if base is None:
        st.info("Укажите «Маржа базовой цены, %» в листе НАСТРОЙКИ и нажмите «Обновить данные».")
        return
    if st.button("Показать план для всех SKU"):
        with st.spinner("Читаю цены и комиссии в Ozon, это 1-2 минуты..."):
            try:
                st.session_state["bp_live"] = fetch_live(sorted(data["items"]))
            except Exception as exc:
                st.session_state.pop("bp_live", None)
                st.error("Не удалось прочитать цены из Ozon. Сообщите разработчику.")
                st.code(str(exc), language="text")
                return
    live = st.session_state.get("bp_live")
    if not live:
        return
    gap = st.slider("Решение менеджера, если цена под маржу выше текущей более чем на, %",
                    min_value=20, max_value=300, value=int(base_price_plan.MANUAL_GAP * 100), step=10)
    only_stock = st.checkbox("Только товары с остатком", value=True)
    rows = build_plan(data, live, base, gap / 100.0)
    if only_stock:
        rows = [r for r in rows if r["stock"] > 0]
    st.caption(f"Маржа базовой цены из НАСТРОЕК: {base:g} %. Товаров в списке: {len(rows)}.")
    counts = Counter(r["action"] for r in rows)
    for col, (key, label) in zip(st.columns(len(ACTIONS)), ACTIONS.items()):
        col.metric(label, counts.get(key, 0))
    choice = st.selectbox("Показать", ["Все"] + list(ACTIONS.values()))
    shown = [r for r in rows if choice == "Все" or ACTIONS[r["action"]] == choice]
    table = pd.DataFrame([{
        "Артикул": r["offer_id"], "Действие": ACTIONS[r["action"]], "Остаток, шт.": r["stock"],
        "Продано за год, шт.": r["units"], "Цена": r["price"], "Новая цена": r["new_price"],
        "Изменение, %": r["change_pct"], "Маржа сейчас, %": r["margin_now"], "Маржа после, %": r["margin_new"],
        "Цена под маржу": r["target_price"], "Цена в ноль": r["break_even"], "Комиссия, %": r["commission"], "Индекс цены": r["index"],
        "Примечание": r["note"],
    } for r in shown])
    st.dataframe(table, width="stretch", hide_index=True)
    st.download_button("Скачать таблицу (CSV)", table.to_csv(index=False).encode("utf-8-sig"),
                       "base_price_plan.csv", "text/csv")


LAUNCH_ACTIONS = {"update": "Записать", "keep": "Без изменений", "skip": "Пропущено"}


def render_launch(config, data):
    from collections import Counter
    from datetime import date
    from pathlib import Path

    import pandas as pd
    import streamlit as st

    st.subheader("Первый запуск: базовые цены от себестоимости costs_all.csv")
    st.caption("Цена считается по себестоимости из costs_all.csv, комиссии Ozon и фактическим расходам на штуку (как в плане и отчётах). "
               "Шаг 1 только считает, шаг 2 записывает цену, зачёркнутую цену и ограничение для акций.")
    margin, floor = data["base"], data.get("floor")
    if margin is None or floor is None:
        st.info("В листе НАСТРОЙКИ нужны строки «Маржа базовой цены, %» и «Маржа нижнего порога, %».")
        return
    today = date.today().isoformat()
    try:
        costs = base_price_apply.parse_costs_csv(Path(config.COSTS_CSV).read_bytes().decode("utf-8-sig"), today)
        db_costs = base_price_apply.read_db_costs(config.DB_PATH, today)
    except Exception as exc:
        st.error("Не удалось прочитать себестоимость.")
        st.code(str(exc), language="text")
        return
    stale = base_price_apply.stale_costs(costs, db_costs)
    st.caption(f"Себестоимость из costs_all.csv: артикулов {len(costs)}.")
    if stale:
        st.warning(f"В базе Пульта себестоимость отличается от costs_all.csv у {len(stale)} артикулов. "
                   "Выполните load_costs и обновите страницу. Запись цен заблокирована.")
    upload = st.file_uploader("Файл остатков поставщика (CSV), по желанию: остатки и маржа при опте",
                              type=["csv"], key="bp_supplier")
    supplier = None
    if upload is not None:
        try:
            supplier = base_price_apply.parse_supplier_csv(upload.getvalue())
            st.caption(f"В файле поставщика позиций: {len(supplier)}.")
        except Exception as exc:
            st.error("Не удалось прочитать файл поставщика.")
            st.code(str(exc), language="text")
            return
    ship = st.number_input("Доставка и упаковка при розничной закупке, ₽ (для сверки с поставщиком)",
                           min_value=0.0, max_value=5000.0, value=365.0, step=5.0)
    discount = st.number_input("Скидка при оптовой закупке, % (для колонки маржи при опте)",
                               min_value=0.0, max_value=50.0, value=10.0, step=1.0)
    only_stock = st.checkbox("Только товары с остатком у поставщика", value=False, disabled=supplier is None)
    params = {"margin": float(margin), "floor_margin": float(floor), "other_pct": data["other_pct"],
              "overhead_pct": data["overhead"], "wholesale_pct": float(discount), "ship": float(ship),
              "only_stock": bool(only_stock and supplier is not None), "supplier": supplier is not None}
    from . import unit_econ_sku
    use_plan = st.checkbox("Считать по плановой юнит-экономике (Юнит-экономика, Плановая, кнопка «Сохранить значения для расчёта цен»)",
                           value=False, key="bp_use_plan")
    if use_plan:
        plan_p = unit_econ_sku.load_params(config)
        if plan_p is None:
            st.warning("Плановые значения ещё не сохранены. Сохраните их на странице «Юнит-экономика», «Плановая».")
        else:
            params.update(margin=plan_p["target_margin"], other_pct=plan_p["acq"] + plan_p["tax"],
                          overhead_pct=plan_p["ads"] + plan_p["misc"] + plan_p["returns"],
                          plan_share=plan_p["logistics_share"])
            st.caption(f"Расчёт по плановой юнит-экономике: маржа {plan_p['target_margin']:g} %, эквайринг и налог "
                       f"{plan_p['acq'] + plan_p['tax']:g} %, общие расходы {params['overhead_pct']:g} %, "
                       f"логистика {plan_p['logistics_share']:g} % между минимумом и максимумом.")
    from . import fact_rates
    own = None
    can_fact = use_plan and params.get("plan_share") is not None
    use_fact = st.checkbox("Уточнять план фактом за период: SKU с продажами от 3 шт. считаются по своей логистике и своему % услуг, остальные по плану",
                           value=False, key="bp_use_fact", disabled=not can_fact)
    if use_fact and can_fact:
        days = int(st.number_input("Период факта, дней (начало сдвигается на 1-е число месяца)", min_value=30,
                                   max_value=365, value=fact_rates.PERIOD_DAYS, step=30, key="bp_fact_days"))
        cached = st.session_state.get("bp_fact")
        if cached is None or cached["days"] != days:
            with st.spinner("Считаю факт по SKU за период..."):
                try:
                    found, span = fact_rates.load_own(days)
                except Exception:
                    import traceback
                    st.error("Не удалось посчитать факт за период.")
                    st.code(traceback.format_exc(), language="text")
                    return
            cached = {"days": days, "own": found, "span": span}
            st.session_state["bp_fact"] = cached
        own = cached["own"]
        params.update(fact_days=days, tax_pct=plan_p["tax"])
        st.caption(f"Факт за {cached['span'][0]} – {cached['span'][1]}: SKU с продажами от {fact_rates.MIN_UNITS} шт.: "
                   f"{len(own)}, остальные по плану.")
    if st.button("1. Показать, что изменится", key="bp_launch_preview"):
        st.session_state.pop("bp_launch", None)
        st.session_state["bp_launch_agree"] = False
        with st.spinner("Читаю цены, комиссии и логистику в Ozon, это 1-2 минуты..."):
            try:
                from .ozon_client import OzonClient
                live = base_price_apply.read_cards(OzonClient(), sorted(costs))
                fixed = {o: float(i["rec"].get("fixed_unit") or 0.0) for o, i in data["items"].items()}
                if params.get("plan_share") is not None:
                    fixed = unit_econ_sku.fixed_logistics(live, params["plan_share"])
                rows = base_price_apply.build_plan(live, costs, params, supplier, params["only_stock"], fixed, own)
                st.session_state["bp_launch"] = {"rows": rows, "live": live, "params": params, "at": time.time()}
            except Exception as exc:
                st.error("Не удалось подготовить список. Сообщите разработчику.")
                st.code(str(exc), language="text")
                return
    state = st.session_state.get("bp_launch")
    if not state:
        return
    rows = state["rows"]
    counts = Counter(r["action"] for r in rows)
    for col, (key, label) in zip(st.columns(3), LAUNCH_ACTIONS.items()):
        col.metric(label, counts.get(key, 0))
    table = pd.DataFrame([{
        "Артикул": r["offer_id"], "Действие": LAUNCH_ACTIONS[r["action"]], "Себестоимость": r["cost"],
        "Остаток у поставщика": r["stock"], "Поставщик + доставка": r["supplier_retail"],
        "Расхождение с поставщиком": r["supplier_diff"], "Цена сейчас": r["price"], "Новая цена": r["new_price"],
        "Изменение, %": r["change_pct"], "Маржа сейчас, %": r["margin_now"], "Маржа после, %": r["margin_new"],
        "Маржа после при опте, %": r["margin_wholesale"], "Зачёркнутая сейчас": r["old_price"],
        "Новая зачёркнутая": r["new_old_price"], "Ограничение сейчас": r["limit"],
        "Новое ограничение": r["new_limit"], "Комиссия, %": r["commission"], "Индекс цены": r["index"],
        "Основа": r.get("basis", ""), "Примечание": r["note"],
    } for r in rows])
    st.dataframe(table, width="stretch", hide_index=True)
    st.download_button("Скачать таблицу (CSV)", table.to_csv(index=False).encode("utf-8-sig"),
                       "base_price_launch.csv", "text/csv")
    items = [r["item"] for r in rows if r["item"]]
    fresh = time.time() - state["at"] < 1800
    same = state["params"] == params
    if not fresh:
        st.warning("Список устарел, нажмите «Показать, что изменится» ещё раз.")
    elif not same:
        st.warning("Настройки изменились, нажмите «Показать, что изменится» ещё раз.")
    count = int(st.number_input("Сколько товаров записать (0 = все)", min_value=0, max_value=5000, value=5, step=1,
                                key="bp_launch_n"))
    chosen = items[:count] if count else items
    st.caption(f"К записи сейчас: {len(chosen)} из {len(items)}.")
    agree = st.checkbox("Я проверил список, записать цены в Ozon", key="bp_launch_agree")
    if st.button("2. Записать в Ozon", disabled=not chosen or not fresh or not same or not agree or bool(stale)):
        with st.spinner("Записываю в Ozon..."):
            from .ozon_client import OzonClient
            before = {i["offer_id"]: state["live"][i["offer_id"]] for i in chosen}
            result = base_price_apply.write_prices(OzonClient(), chosen, before,
                                                   Path(config.DB_PATH).resolve().parent / "logs")
        st.session_state.pop("bp_launch", None)
        if result["aborted"]:
            st.error(f"Цены в Ozon изменились после просмотра ({len(result['aborted'])} товаров). "
                     "Запись не выполнена, нажмите «Показать, что изменится» ещё раз.")
        elif result["failed"] or result["problems"]:
            st.error(f"Записано {result['sent']}, отклонено Ozon: {len(result['failed'])}, "
                     f"не совпало после проверки: {len(result['problems'])}.")
            st.code(str(result["failed"][:5]), language="text")
            st.code(str(result["problems"][:20]), language="text")
        else:
            st.success(f"Записано товаров: {result['sent']}. Журнал с прежними ценами: {result['journal']}")


def render(config):
    import pandas as pd
    import streamlit as st

    st.title("Базовая цена")
    st.write("Карточка SKU: прибыль и маржа при текущей цене и цена под нужную маржу с учётом общих расходов. "
             "Страница только считает, в Ozon ничего не записывает.")
    if st.button("Обновить данные") or "bp_data" not in st.session_state:
        st.session_state.pop("bp_live", None)
        with st.spinner("Читаю базу и лист НАСТРОЙКИ..."):
            try:
                st.session_state["bp_data"] = load_data(config)
            except Exception as exc:
                st.session_state.pop("bp_data", None)
                import traceback
                st.error("Не удалось подготовить данные. Сообщите разработчику.")
                st.code(traceback.format_exc(), language="text")
                return
    data = st.session_state["bp_data"]
    base = data["base"]
    st.caption(f"Общие расходы Ozon: {data['overhead']:.1f} % выручки. Цены из базы на {data['fetched'] or 'неизвестную дату'}.")
    render_bulk(data)
    st.divider()
    render_launch(config, data)
    st.divider()
    st.subheader("Карточка SKU")
    if base is None:
        st.info(f"В листе НАСТРОЙКИ нет строки «Маржа базовой цены, %». Для примера взято {DEFAULT_MARGIN:.0f} %.")
    query = st.text_input("Артикул").strip()
    if not query:
        return
    hits = find_offers(data["items"], query)
    if not hits:
        st.warning("Такой артикул не найден.")
        return
    offer = hits[0] if len(hits) == 1 else st.selectbox("Найдено несколько, выберите", hits[:50])
    eco, rec = data["items"][offer]["eco"], data["items"][offer]["rec"]
    margin = st.number_input("Маржа для расчёта, %", min_value=0.0, max_value=89.0,
                             value=float(base if base is not None else DEFAULT_MARGIN), step=1.0)
    if eco["cost_unit"] <= 0:
        st.warning("У SKU нет себестоимости, расчёт невозможен.")
        return
    price, source = live_price(st, offer, rec["price"])
    if price <= 0:
        st.warning("Цену не удалось получить ни из Ozon, ни из базы.")
        return
    basis = rec.get("basis") or ""
    comm = live_commission(st, offer)
    if comm:
        rec = {**rec, "rates_pct": rec["rates_pct"] - rec["commission_pct"] + comm, "commission_pct": comm}
        basis = "; ".join(x for x in basis.split("; ") if x and "комиссия" not in x)
    st.caption(f"Цена {source}." + (" Комиссия по товару из Ozon." if comm else "")
               + (f" Расчёт: {basis}." if basis else ""))
    card = price_card.sku_card(eco, rec, data["overhead"], price, margin)
    one, two, three = st.columns(3)
    one.metric("Цена сейчас", money(price))
    two.metric("Прибыль на штуку", money(card["profit_unit"]))
    three.metric("Маржа сейчас", f"{card['margin_now']:.1f} %")
    if card["target_price"] is None:
        st.error("При таких тарифах цену под эту маржу получить нельзя.")
    else:
        a, b, c = st.columns(3)
        a.metric(f"Цена под маржу {margin:.0f} %", money(card["target_price"]))
        b.metric("Цена в следующем запуске (шаг до ±15 %)", money(card["next_price"]))
        c.metric("Изменение", f"{(card['next_price'] / price - 1) * 100:+.1f} %")
    st.dataframe(pd.DataFrame([
        {"Показатель": "Себестоимость, ₽", "Значение": round(card["cost"], 2)},
        {"Показатель": "Комиссия Ozon, %", "Значение": round(card["commission_pct"], 2)},
        {"Показатель": "Эквайринг и налог, %", "Значение": round(rec["rates_pct"] - card["commission_pct"], 2)},
        {"Показатель": "Фиксированные расходы на штуку, ₽", "Значение": round(card["fixed_unit"], 2)},
        {"Показатель": "Общие расходы, %", "Значение": round(data["overhead"], 2)},
    ]), width="stretch", hide_index=True)