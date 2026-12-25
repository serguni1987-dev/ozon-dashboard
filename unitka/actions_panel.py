"""Пульт: страница «Акции Ozon». Товары в акциях, цена участия против ограничения, вывод из акций с журналом."""
from __future__ import annotations

import time
from pathlib import Path

from . import actions_apply

VERDICTS = {"ok": "Выгодно", "thin": "На грани", "loss": "Убыток"}

SCOPES = {actions_apply.SCOPE_PROBLEM: "Только проблемные: в акции дешевле базовой цены и ниже ограничения или в убыток",
          actions_apply.SCOPE_ALL: "Все товары выбранных акций"}


def econ_from_data(data):
    """{артикул: {cost, fixed, rates}} из данных страницы «Базовая цена» для оценки прибыли по цене в акции."""
    econ = {}
    for offer, item in ((data or {}).get("items") or {}).items():
        eco, rec = item.get("eco") or {}, item.get("rec") or {}
        cost, rates = eco.get("cost_unit"), rec.get("rates_pct")
        if not cost or rates is None:
            continue
        econ[str(offer)] = {"cost": float(cost), "fixed": float(rec.get("fixed_unit") or 0.0),
                            "rates": float(rates) + float((data or {}).get("overhead") or 0.0)}
    return econ


def _db_lookup(offer):
    from .readonly_db import open_readonly
    row = open_readonly().cursor().execute(
        "SELECT p.cost_price, cp.sales_percent_fbs FROM products p "
        "LEFT JOIN current_prices cp ON cp.offer_id = p.offer_id WHERE p.offer_id = ?", (offer,)).fetchone()
    return (row[0], row[1]) if row else None


def add_fallback(econ, data, offers, lookup=None):
    """Для SKU вне «Базовой цены»: себестоимость из products, комиссия из current_prices, остальное - медианы по известным SKU."""
    import statistics
    recs = [(item.get("rec") or {}) for item in ((data or {}).get("items") or {}).values()]
    extra = [float(r["rates_pct"]) - float(r["commission_pct"]) for r in recs
             if r.get("rates_pct") is not None and r.get("commission_pct") is not None]
    fixed = [float(r["fixed_unit"]) for r in recs if r.get("fixed_unit") is not None]
    if not extra or not fixed:
        return econ
    extra_pct, fixed_unit = statistics.median(extra), statistics.median(fixed)
    overhead = float((data or {}).get("overhead") or 0.0)
    lookup = lookup or _db_lookup
    result = dict(econ)
    for offer in sorted({o for o in offers if o and o not in econ}):
        found = lookup(offer)
        if not found or not found[0] or not found[1]:
            continue
        result[offer] = {"cost": float(found[0]), "fixed": fixed_unit,
                         "rates": float(found[1]) + extra_pct + overhead, "estimate": True}
    return result


def plan_econ(data, offers, plan_p, fixed, lookup=None):
    """Экономика по плановым параметрам (как в «Первом запуске»): комиссия по SKU, эквайринг, налог и общие расходы из плана."""
    pct = sum(float(plan_p[k]) for k in ("acq", "tax", "ads", "misc", "returns"))
    items = (data or {}).get("items") or {}
    lookup = lookup or _db_lookup
    result = {}
    for offer in sorted({o for o in offers if o}):
        if offer not in fixed:
            continue
        item = items.get(offer) or {}
        cost = (item.get("eco") or {}).get("cost_unit")
        comm = (item.get("rec") or {}).get("commission_pct")
        if not cost or not comm:
            found = lookup(offer)
            if not found:
                continue
            cost, comm = cost or found[0], comm or found[1]
        if not cost or not comm:
            continue
        result[offer] = {"cost": float(cost), "fixed": float(fixed[offer]), "rates": float(comm) + pct, "estimate": False}
    return result


def plan_rows(config, data, pairs, offers, stocks):
    """Строки акций с вердиктом по плановым параметрам; пусто, если план или логистику Ozon прочитать не удалось."""
    try:
        from . import base_price_apply, unit_econ_sku
        from .ozon_client import OzonClient
        plan_p = unit_econ_sku.load_params(config)
        if plan_p is None:
            return []
        names = sorted({o for o in offers.values() if o})
        live = base_price_apply.read_cards(OzonClient(), names)
        fixed = unit_econ_sku.fixed_logistics(live, plan_p["logistics_share"])
        econ = plan_econ(data, names, plan_p, fixed)
        return actions_apply.build_rows(pairs, offers, econ, stocks) if econ else []
    except Exception:
        return []


def read_state(config):
    """Читает акции, артикулы и остатки Ozon. Экономика берётся из «Базовой цены», если она доступна."""
    import streamlit as st

    from .ozon_client import OzonClient

    client = OzonClient()
    pairs = actions_apply.read_participation(client)
    offers = actions_apply.offers_by_pid(client, [p["id"] for _, p in pairs])
    stocks = actions_apply.ozon_stocks(client, offers.values())
    data = st.session_state.get("bp_data")
    if data is None:
        try:
            from . import base_price_panel
            data = base_price_panel.load_data(config)
            st.session_state["bp_data"] = data
        except Exception:
            data = None
    econ = econ_from_data(data)
    econ = add_fallback(econ, data, offers.values())
    rows = actions_apply.build_rows(pairs, offers, econ, stocks)
    return {"rows": rows, "rows_plan": plan_rows(config, data, pairs, offers, stocks),
            "at": time.time(), "econ": bool(econ)}


def render(config):
    import pandas as pd
    import streamlit as st

    st.title("Акции Ozon")
    st.write("Товары в акциях: цена участия против вашего ограничения, оценка прибыли и остаток на Ozon. "
             "Ниже можно вывести товары из акций. Сначала читается состояние, затем отдельный шаг записи.")
    if st.button("Прочитать акции из Ozon", key="ac_read"):
        st.session_state.pop("ac_state", None)
        st.session_state["ac_agree"] = False
        with st.spinner("Читаю акции, товары и остатки в Ozon, это 1-3 минуты..."):
            try:
                st.session_state["ac_state"] = read_state(config)
            except Exception as exc:
                st.error("Не удалось прочитать акции. Сообщите разработчику.")
                st.code(str(exc), language="text")
                return
    state = st.session_state.get("ac_state")
    if not state:
        return
    rows = state["rows"]
    plan_view = state.get("rows_plan") or []
    if plan_view:
        pick_basis = st.radio("Расходы для вердикта", ["План", "Факт 2026"], horizontal=True, key="ac_basis",
                              help="План: эквайринг, налог, реклама, прочее и возвраты из плановой юнит-экономики, "
                                   "логистика по габаритам из Ozon (как в «Первом запуске»). "
                                   "Факт 2026: средние фактические расходы магазина с начала года.")
        if pick_basis == "План":
            rows = plan_view
    else:
        st.caption("План недоступен, вердикт по фактическим расходам 2026 года.")
    basis_note = "плановые расходы" if plan_view and rows is plan_view else "фактические расходы 2026"
    if not state["econ"]:
        st.warning("Оценка прибыли недоступна: не удалось прочитать экономику товаров. Откройте «Базовая цена» и повторите.")
    titles = {r["action_id"]: f"{r['action']} ({r['type']})" for r in rows}
    chosen_ids = st.multiselect("Акции", list(titles), format_func=lambda i: titles[i], key="ac_actions")
    only_stock = st.checkbox("Только товары с остатком на Ozon", key="ac_stock")
    shown = [r for r in rows if (not chosen_ids or r["action_id"] in chosen_ids)
             and (not only_stock or (r["ozon_stock"] or 0) > 0)]
    one, two, three, four = st.columns(4)
    one.metric("Строк в акциях", len(shown))
    two.metric("Ниже ограничения", sum(r["below_limit"] for r in shown))
    three.metric("Убыточных (оценка)", sum(r["loss"] for r in shown))
    four.metric("С остатком на Ozon", sum((r["ozon_stock"] or 0) > 0 for r in shown))
    table = pd.DataFrame([{
        "Акция": r["action"], "Тип": r["type"], "Режим": r["add_mode"], "Артикул": r["offer_id"],
        "Базовая цена": r["base_price"], "Цена в акции": r["action_price"], "Скидка в акции, %": r["discount_pct"],
        "Ограничение": r["limit"],
        "Ниже ограничения": "да" if r["below_limit"] else "", "Себестоимость": r["cost"],
        "Прибыль на штуку (оценка)": r["profit"], "Маржа, %": r["margin_pct"], "Цена безубытка": r["break_even"], "Цена для маржи 10%": r["target_price"], "Вердикт": VERDICTS.get(r["verdict"], "") + (" (оценка)" if r.get("estimate") and r["verdict"] else ""), "Остаток на Ozon": r["ozon_stock"],
        "Акция до": r["end"][:10],
    } for r in shown])
    verdicts = [r["verdict"] for r in shown]
    st.caption(f"Выгодно: {verdicts.count('ok')}, на грани: {verdicts.count('thin')}, убыток: {verdicts.count('loss')}. "
               f"«Выгодно» — маржа при цене акции не ниже 10%. Расчёт: {basis_note}.")
    st.dataframe(table, width="stretch", hide_index=True)
    st.download_button("Скачать таблицу (CSV)", table.to_csv(index=False).encode("utf-8-sig"),
                       "actions_overview.csv", "text/csv")

    st.subheader("Убрать из акций")
    scope_key = st.radio("Что убирать", list(SCOPES), format_func=lambda k: SCOPES[k], key="ac_scope")
    if scope_key == actions_apply.SCOPE_ALL and not chosen_ids:
        st.info("Для режима «Все товары» выберите акции в списке выше.")
    count = int(st.number_input("Сколько товаров убрать (0 = все подходящие)", min_value=0, max_value=5000,
                                value=5, step=1, key="ac_n"))
    chosen = actions_apply.pick(rows, chosen_ids, scope_key, only_stock, count)
    st.caption(f"К выводу из акций сейчас: {len(chosen)} товаров в {len({r['action_id'] for r in chosen})} акциях. "
               "Из акции товар уходит целиком, цена участия пропадает.")
    fresh = time.time() - state["at"] < 1800
    if not fresh:
        st.warning("Данные устарели, нажмите «Прочитать акции из Ozon» ещё раз.")
    agree = st.checkbox("Я проверил список, убрать эти товары из акций", key="ac_agree")
    if scope_key == actions_apply.SCOPE_ALL:
        st.warning("Режим «Все товары»: из выбранных акций уйдут и товары без проблем, включая выгодные.")
    if st.button("Убрать из акций", disabled=not chosen or not fresh or not agree):
        with st.spinner("Убираю товары из акций..."):
            from .ozon_client import OzonClient
            result = actions_apply.remove_products(OzonClient(), chosen, Path(config.DB_PATH).resolve().parent / "logs")
        st.session_state.pop("ac_state", None)
        from . import log_change
        _saved, log_error = log_change.log_many(actions_apply.journal_entries(result["removed"], result["journal"]),
                                                str(config.DB_PATH))
        if log_error:
            st.warning("Запись в общий журнал изменений не сохранена: " + log_error)
        if result["errors"] or result["rejected"] or result["still_in"] or not result["verified"]:
            st.error(f"Отправлено {result['sent']}, убрано {len(result['removed'])}, "
                     f"осталось в акциях {len(result['still_in'])}, отклонено Ozon {len(result['rejected'])}.")
            st.code("\n".join(result["errors"][:5]) or "-", language="text")
            st.code(str(result["rejected"][:10]), language="text")
            st.write("Убраны: " + (", ".join(sorted({r["offer_id"] for r in result["removed"]})) or "-"))
            st.code("Остались в акциях: " + (", ".join(r["offer_id"] for r in result["still_in"][:30]) or "-"), language="text")
            st.caption(f"Журнал: {result['journal']}")
        else:
            names = ", ".join(sorted({r["offer_id"] or str(r["product_id"]) for r in result["removed"]}))
            st.success(f"Убрано товаров: {len(result['removed'])}. Артикулы: {names}. Журнал: {result['journal']}")
