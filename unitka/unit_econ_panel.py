"""Пульт: страница «Юнит-экономика». Фактическая (любой период) и плановая. Только чтение."""
from __future__ import annotations

import json
import time
import traceback
from datetime import date, timedelta
from pathlib import Path

DEFAULT_PLAN = {"units": 300.0, "price": 15000.0, "cost": 3000.0, "commission_pct": 52.0,
                "other_pct": 2.4, "tax_pct": 1.0, "fixed_per_unit": 529.0,
                "ads": 100000.0, "other_overhead": 20000.0, "target_margin": 10.0}
FIELDS = [
    ("units", "Продажи, шт. в месяц", 10.0),
    ("price", "Средняя цена продажи, ₽", 100.0),
    ("cost", "Средняя себестоимость, ₽", 50.0),
    ("commission_pct", "Комиссия Ozon, %", 0.5),
    ("other_pct", "Эквайринг и прочие услуги, % выручки", 0.1),
    ("tax_pct", "Налог, % выручки", 0.5),
    ("fixed_per_unit", "Логистика и возвраты на штуку, ₽", 10.0),
    ("ads", "Реклама, ₽ в месяц", 5000.0),
    ("other_overhead", "Подписки, штрафы, баллы и прочее, ₽ в месяц", 1000.0),
    ("target_margin", "Целевая маржа, %", 1.0),
]


def _f(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def plan_calc(p):
    units, price = _f(p["units"]), _f(p["price"])
    revenue = units * price
    commission = revenue * _f(p["commission_pct"]) / 100.0
    other = revenue * _f(p["other_pct"]) / 100.0
    tax = revenue * _f(p["tax_pct"]) / 100.0
    logistics = units * _f(p["fixed_per_unit"])
    cogs = units * _f(p["cost"])
    ads, other_overhead = _f(p["ads"]), _f(p["other_overhead"])
    overhead = ads + other_overhead
    profit = revenue - commission - other - tax - logistics - cogs - overhead
    per_unit = price * (1 - (_f(p["commission_pct"]) + _f(p["other_pct"]) + _f(p["tax_pct"])) / 100.0) \
        - _f(p["fixed_per_unit"]) - _f(p["cost"])
    return {
        "revenue": revenue, "commission": commission, "other": other, "tax": tax, "logistics": logistics,
        "cogs": cogs, "ads": ads, "other_overhead": other_overhead, "overhead": overhead, "profit": profit,
        "margin_pct": profit / revenue * 100.0 if revenue > 0 else 0.0,
        "ads_pct": ads / revenue * 100.0 if revenue > 0 else 0.0,
        "overhead_pct": overhead / revenue * 100.0 if revenue > 0 else 0.0,
        "per_unit_before_overhead": per_unit,
        "break_even_units": overhead / per_unit if per_unit > 0 else None,
    }


def price_for_target(p, target=None):
    """Средняя цена, при которой плановая маржа равна target (общие расходы делятся на штуки)."""
    target = _f(p["target_margin"]) if target is None else target
    units = _f(p["units"])
    rates = _f(p["commission_pct"]) + _f(p["other_pct"]) + _f(p["tax_pct"]) + target
    denom = 1 - rates / 100.0
    if units <= 0 or denom < 0.10:
        return None
    return (_f(p["cost"]) + _f(p["fixed_per_unit"]) + (_f(p["ads"]) + _f(p["other_overhead"])) / units) / denom


def defaults_from_fact(eco, months):
    t = eco["totals"]
    units = _f(t.get("units"))
    if units <= 0 or months <= 0:
        return {}
    return {"units": round(units / months, 1), "price": round(_f(t["income"]) / units, 0),
            "cost": round(_f(t["cogs"]) / units, 0), "commission_pct": round(_f(t["commission_pct"]), 1),
            "other_pct": round(_f(t["svc_pct_pct"]), 1), "fixed_per_unit": round(_f(t["fixed_per_unit"]), 0),
            "ads": 0.0, "other_overhead": round(_f(t["overhead"]) / months, 0)}


def period_presets(today):
    first = today.replace(day=1)
    prev_end = first - timedelta(days=1)
    return {"Текущий месяц": (first, today), "Прошлый месяц": (prev_end.replace(day=1), prev_end),
            "Последние 30 дней": (today - timedelta(days=29), today),
            "С начала года": (date(today.year, 1, 1), today), "Свой период": None}


def fact_totals(eco):
    t = eco["totals"]
    return {"income": _f(t["income"]), "commission": _f(t["commission"]), "svc": _f(t["svc_sku"]),
            "overhead": _f(t["overhead"]), "cogs": _f(t["cogs"]), "profit": _f(t["gross_profit"]),
            "margin_pct": _f(t["margin_pct"]), "units": _f(t["units"]),
            "commission_pct": _f(t["commission_pct"]), "overhead_pct": _f(t["overhead_pct"]),
            "fixed_per_unit": _f(t["fixed_per_unit"])}


def fact_rows(eco, only_active=True):
    rows = []
    for sku, s in eco["skus"].items():
        if only_active and not (s["units"] or s["income"]):
            continue
        rows.append({"Артикул": s.get("offer_id") or str(sku), "SKU": sku, "Штук": round(s["units"], 1),
                     "Выручка": round(s["income"]), "Комиссия": round(s["commission"]),
                     "Услуги Ozon": round(s["svc_fixed"] + s["svc_pct"]), "Общие расходы": round(s["overhead"]),
                     "Себестоимость": round(s["cogs"]), "Прибыль": round(s["profit"]),
                     "Маржа, %": round(s["margin_pct"], 1)})
    rows.sort(key=lambda r: r["Прибыль"])
    return rows


def load_fact(date_from, date_to):
    from . import unit_core
    from .readonly_db import open_readonly

    end = (date.fromisoformat(date_to) + timedelta(days=1)).isoformat()
    conn = open_readonly()
    try:
        return unit_core.sku_economics(conn.cursor(), date_from, end)
    finally:
        conn.close()


def money(value):
    return f"{value:,.0f} ₽".replace(",", " ")


def _cached_fact(st, d_from, d_to, force=False):
    cache = st.session_state.setdefault("ue_cache", {})
    key = (d_from, d_to)
    hit = cache.get(key)
    if hit and not force and time.time() - hit[0] < 300:
        return hit[1]
    eco = load_fact(d_from, d_to)
    cache[key] = (time.time(), eco)
    return eco


def render_fact(config=None):
    import pandas as pd
    import streamlit as st

    today = date.today()
    presets = period_presets(today)
    choice = st.radio("Период", list(presets), horizontal=True, key="ue_period")
    if presets[choice] is None:
        picked = st.date_input("Даты (с — по)", value=(today.replace(day=1), today), key="ue_dates")
        if not isinstance(picked, tuple) or len(picked) != 2:
            st.info("Выберите обе даты.")
            return
        d_from, d_to = picked
    else:
        d_from, d_to = presets[choice]
    if d_from > d_to:
        st.error("Начало периода позже конца.")
        return
    force = st.button("Пересчитать", key="ue_recalc")
    try:
        eco = _cached_fact(st, d_from.isoformat(), d_to.isoformat(), force)
    except Exception:
        st.error("Не удалось посчитать фактическую юнит-экономику.")
        st.code(traceback.format_exc(), language="text")
        return
    t = fact_totals(eco)
    st.caption(f"Период: {d_from:%d.%m.%Y} – {d_to:%d.%m.%Y}. Закрытые месяцы берутся из отчёта о реализации, "
               "открытый месяц из начислений. Для точных цифр выбирайте целые месяцы.")
    from .unit_econ_extra import render_extra, render_summary, target_margin

    render_summary(st, eco, t, target_margin(config), money)
    one, two, three, four = st.columns(4)
    one.metric("Выручка", money(t["income"]))
    two.metric("Комиссия Ozon", money(t["commission"]), f"{t['commission_pct']:.1f} % выручки", delta_color="off")
    three.metric("Услуги Ozon по SKU", money(t["svc"]))
    four.metric("Общие расходы (реклама и др.)", money(t["overhead"]), f"{t['overhead_pct']:.1f} % выручки", delta_color="off")
    five, six, seven, eight = st.columns(4)
    five.metric("Себестоимость", money(t["cogs"]))
    six.metric("Прибыль", money(t["profit"]))
    seven.metric("Маржа", f"{t['margin_pct']:.1f} %")
    eight.metric("Продано, шт.", f"{t['units']:,.0f}".replace(",", " "), f"фикс на шт. {t['fixed_per_unit']:.0f} ₽", delta_color="off")
    only_active = st.checkbox("Только товары с продажами", value=True, key="ue_active")
    table = pd.DataFrame(fact_rows(eco, only_active))
    min_units = st.number_input("Скрыть SKU с продажами меньше, шт.", min_value=0, value=0, step=1, key="ue_min_units")
    if min_units > 0 and not table.empty:
        table = table[table["Штук"] >= min_units]
    st.dataframe(table, width="stretch", hide_index=True)
    st.download_button("Скачать таблицу (CSV)", table.to_csv(index=False).encode("utf-8-sig"),
                       "unit_fact.csv", "text/csv")
    from . import unit_econ_insights as insights

    for text in insights.data_warnings(eco):
        st.warning(text)
    drivers = pd.DataFrame(insights.driver_rows(eco))
    with st.expander("Почему SKU убыточны: что выше типичного"):
        st.caption("Доли расходов в выручке SKU. «Выше типичного» - статья, которая сильнее всего превышает медиану "
                   f"по SKU от {insights.MIN_UNITS} штук. SKU с малыми продажами помечены: по ним вывод ненадёжен.")
        if drivers.empty:
            st.info("Нет SKU с продажами за период.")
        else:
            only_loss = st.checkbox("Только убыточные", value=True, key="ue_only_loss")
            view = drivers[drivers["Прибыль"] < 0] if only_loss else drivers
            st.dataframe(view, width="stretch", hide_index=True)
    from .unit_econ_loss import loss_rows, loss_summary

    with st.expander("Убыточные SKU: цена выхода в плюс"):
        target_m = st.number_input("Целевая маржа, %", min_value=0.0, max_value=60.0, value=10.0, step=1.0, key="ue_loss_target")
        loss = loss_rows(eco, target_m, insights.MIN_UNITS)
        if not loss:
            st.info("Убыточных SKU с продажами за период нет.")
        else:
            sm = loss_summary(loss)
            one_l, two_l, three_l = st.columns(3)
            one_l.metric("Убыточных SKU", f"{sm['count']}")
            two_l.metric("Потери за период", money(sm["total_loss"]))
            three_l.metric(f"Из них от {insights.MIN_UNITS} штук", f"{sm['reliable_count']}",
                           f"потери {money(sm['reliable_loss'])}", delta_color="off")
            st.caption("Цена выхода считается по собственным процентам SKU (комиссия, услуги, доля общих расходов в выручке) "
                       "и его себестоимости. Налог не учтён, спрос при росте цены не меняется. SKU с малыми продажами помечены.")
            hide_small = st.checkbox("Скрыть SKU с малыми продажами", value=True, key="ue_loss_hide")
            loss_df = pd.DataFrame([r for r in loss if not (hide_small and r["Мало продаж"])])
            st.dataframe(loss_df, width="stretch", hide_index=True)
            st.download_button("Скачать убыточные SKU (CSV)", loss_df.to_csv(index=False).encode("utf-8-sig"),
                               "unit_loss_skus.csv", "text/csv", key="ue_loss_csv")
    render_extra(st, pd, eco, table, loss, config, d_from, d_to, money)
    with st.expander("Динамика по месяцам (с начала года)"):
        if st.button("Показать помесячно", key="ue_monthly_btn"):
            st.session_state["ue_monthly_on"] = True
        if st.session_state.get("ue_monthly_on"):
            from .unit_econ_monthly import month_ranges, monthly_rows
            try:
                rows = monthly_rows(lambda a, b: _cached_fact(st, a, b), month_ranges(today.year, today))
            except Exception:
                st.error("Не удалось посчитать помесячно.")
                st.code(traceback.format_exc(), language="text")
            else:
                monthly = pd.DataFrame(rows)
                st.line_chart(monthly.set_index("Месяц")[["Маржа, %", "Комиссия, %", "Общие расходы, %"]])
                st.dataframe(monthly, width="stretch", hide_index=True)
                st.caption("Текущий месяц посчитан по сегодняшний день.")
    with st.expander("План против факта (за выбранный период)"):
        from .unit_econ_compare import compare_rows

        plan = dict(DEFAULT_PLAN)
        source = "значения по умолчанию"
        if config is not None:
            try:
                plan.update(json.loads(_plan_path(config).read_text(encoding="utf-8")))
                source = "сохранённый план"
            except (OSError, ValueError):
                pass
        months = max(((d_to - d_from).days + 1) / 30.4, 0.1)
        st.caption(f"План: {source} (вкладка «Плановая»). Факт: {d_from:%d.%m.%Y} – {d_to:%d.%m.%Y}, в пересчёте на месяц. "
                   "Прибыль и маржа до налога: в факте налог не учтён.")
        st.dataframe(pd.DataFrame(compare_rows(plan, plan_calc(plan), eco, months)), width="stretch", hide_index=True)


def _plan_path(config):
    return Path(config.DB_PATH).with_name("unit_plan.json")


def _init_plan(st, config):
    if "up_units" in st.session_state:
        return
    saved = {}
    try:
        saved = json.loads(_plan_path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    for key, _label, _step in FIELDS:
        st.session_state[f"up_{key}"] = float(saved.get(key, DEFAULT_PLAN[key]))


def _fill_from_fact():
    import streamlit as st

    today = date.today()
    months = max((today - date(today.year, 1, 1)).days / 30.4, 1.0)
    try:
        values = defaults_from_fact(_cached_fact(st, date(today.year, 1, 1).isoformat(), today.isoformat()), months)
    except Exception:
        st.session_state["up_error"] = traceback.format_exc()
        return
    st.session_state.pop("up_error", None)
    for key, value in values.items():
        st.session_state[f"up_{key}"] = float(value)


def _apply_scenario(values):
    import streamlit as st

    for key, _label, _step in FIELDS:
        st.session_state[f"up_{key}"] = float(values.get(key, DEFAULT_PLAN[key]))


def render_plan(config):
    import pandas as pd
    import streamlit as st

    _init_plan(st, config)
    st.caption("Плановая юнит-экономика на месяц: впишите, сколько хотите продавать и тратить на рекламу.")
    st.button("Подставить факт за год (реклама = 0, общие расходы в «прочее»)", on_click=_fill_from_fact, key="up_fill")
    if st.session_state.get("up_error"):
        st.error("Не удалось взять факт.")
        st.code(st.session_state["up_error"], language="text")
    cols = st.columns(2)
    for i, (key, label, step) in enumerate(FIELDS):
        cols[i % 2].number_input(label, min_value=0.0, step=step, key=f"up_{key}")
    plan = {key: st.session_state[f"up_{key}"] for key, _l, _s in FIELDS}
    res = plan_calc(plan)
    one, two, three, four = st.columns(4)
    one.metric("Прибыль в месяц", money(res["profit"]))
    two.metric("Маржа", f"{res['margin_pct']:.1f} %")
    three.metric("ДРР (реклама / выручка)", f"{res['ads_pct']:.1f} %")
    four.metric("Общие расходы, % выручки", f"{res['overhead_pct']:.1f} %")
    revenue = res["revenue"]
    lines = [("Выручка", revenue), ("Комиссия Ozon", -res["commission"]), ("Эквайринг и прочие услуги", -res["other"]),
             ("Налог", -res["tax"]), ("Логистика и возвраты", -res["logistics"]), ("Себестоимость", -res["cogs"]),
             ("Реклама", -res["ads"]), ("Подписки, штрафы и прочее", -res["other_overhead"]), ("Прибыль", res["profit"])]
    st.dataframe(pd.DataFrame([{"Показатель": n, "₽ в месяц": round(v),
                                "% выручки": round(v / revenue * 100, 1) if revenue > 0 else None} for n, v in lines]),
                 width="stretch", hide_index=True)
    target = price_for_target(plan)
    be = res["break_even_units"]
    st.info(f"Средняя цена под маржу {plan['target_margin']:g} %: "
            + (money(target) if target else "недостижима") + ". Точка безубыточности по общим расходам: "
            + (f"{be:,.0f} шт. в месяц".replace(",", " ") if be else "недостижима")
            + f". Для листа НАСТРОЙКИ «Общие расходы, %» при этом плане: {res['overhead_pct']:.1f} %.")
    from .unit_econ_whatif import breakeven, factors, grid

    be = breakeven(plan)
    if be["units_zero"] is None:
        st.warning("При этой цене и затратах каждая штука приносит убыток: объём продаж не поможет, нужна цена выше или затраты ниже.")
    else:
        tail = (f"до маржи {be['target']:.0f} % - {be['units_target']:.0f} шт./мес" if be["units_target"] is not None
                else f"маржа {be['target']:.0f} % только за счёт цены или затрат, объёмом не достигается")
        st.info(f"Безубыточность при текущей цене: {be['units_zero']:.0f} шт./мес (сейчас в плане {be['units_now']:.1f}); {tail}.")
    with st.expander("Что если: цена и объём продаж"):
        st.caption("Строки - изменение средней цены, столбцы - изменение объёма продаж. Остальные значения берутся из полей выше, "
                   "общие расходы в рублях не меняются.")
        drop = st.number_input("Падение продаж при росте цены на 10 %, %", min_value=0.0, max_value=100.0, value=0.0, step=1.0, key="whatif_drop")
        ads_unit = st.number_input("Реклама на каждую дополнительную штуку, ₽", min_value=0.0, value=0.0, step=10.0, key="whatif_ads")
        profit_tbl, margin_tbl = grid(plan, demand_drop_pct=drop, ads_per_extra_unit=ads_unit)
        st.write("Прибыль, ₽ в месяц")
        st.dataframe(pd.DataFrame(profit_tbl), width="stretch", hide_index=True)
        st.write("Маржа, %")
        st.dataframe(pd.DataFrame(margin_tbl), width="stretch", hide_index=True)
    with st.expander("Что если: один фактор"):
        st.caption("Как меняется прибыль плана, если изменить только одну строку. Остальное остаётся как выше.")
        st.dataframe(pd.DataFrame(factors(plan)), width="stretch", hide_index=True)
    from . import unit_econ_scenarios as sc

    with st.expander("Сценарии плана"):
        spath = sc.scenarios_path(_plan_path(config))
        store = sc.load_scenarios(spath)
        st.caption("Сохраняйте разные наборы значений (например, «базовый» и «с повышением цен») и сравнивайте их рядом.")
        name = st.text_input("Название сценария", key="sc_name")
        if st.button("Сохранить текущие значения как сценарий", key="sc_save"):
            if not name.strip():
                st.warning("Введите название сценария.")
            else:
                store[name.strip()] = dict(plan)
                try:
                    sc.save_scenarios(spath, store)
                    st.success(f"Сценарий «{name.strip()}» сохранён.")
                except OSError as exc:
                    st.error(f"Не удалось сохранить: {exc}")
        if store:
            pick = st.selectbox("Сценарий", list(store), key="sc_pick")
            left, right = st.columns(2)
            left.button("Загрузить в поля", key="sc_load", on_click=_apply_scenario, args=(store[pick],))
            if right.button("Удалить сценарий", key="sc_del"):
                store.pop(pick, None)
                try:
                    sc.save_scenarios(spath, store)
                except OSError as exc:
                    st.error(f"Не удалось удалить: {exc}")
                else:
                    st.rerun()
            compare = {"Текущие поля": dict(plan)}
            compare.update(store)
            st.dataframe(pd.DataFrame(sc.compare_rows(compare, plan_calc)), width="stretch", hide_index=True)
        else:
            st.info("Сценариев пока нет.")
    from . import unit_econ_sku
    unit_econ_sku.render(config)
    if st.button("Сохранить плановые значения", key="up_save"):
        try:
            _plan_path(config).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            st.success("Сохранено.")
        except OSError as exc:
            st.error(f"Не удалось сохранить: {exc}")


def render(config):
    import streamlit as st

    st.title("Юнит-экономика")
    st.write("Фактическая считается по данным Ozon в базе Пульта, плановая по вашим вводным. "
             "Страница только считает, в Ozon и Google Sheets ничего не записывает.")
    fact_tab, plan_tab = st.tabs(["Фактическая", "Плановая"])
    with fact_tab:
        render_fact(config)
    with plan_tab:
        render_plan(config)
