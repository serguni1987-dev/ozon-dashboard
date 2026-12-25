"""Пульт: плановая юнит-экономика по каждому SKU «с нуля», без истории продаж. Только чтение."""
from __future__ import annotations

import json
import traceback
from datetime import date
from pathlib import Path

from .unit_econ_panel import _f

DEFAULTS = {"acq": 2.4, "tax": 1.0, "ads": 5.0, "misc": 3.0, "returns": 2.0,
            "logistics_share": 100.0, "target_margin": 10.0}
LABELS = [
    ("acq", "Эквайринг и прочие услуги Ozon, % цены", 0.1),
    ("tax", "Налог, % цены", 0.5),
    ("ads", "Реклама (ДРР), % цены", 0.5),
    ("misc", "Прочие расходы: подписки, штрафы, платные отзывы, % цены", 0.5),
    ("returns", "Потери на невыкупах и возвратах, % цены", 0.5),
    ("logistics_share", "Логистика: где между минимумом и максимумом тарифа Ozon, %", 10.0),
    ("target_margin", "Целевая маржа, %", 1.0),
]
HELP = {
    "acq": "Эквайринг и другие услуги, которые Ozon удерживает с продажи сверх комиссии и логистики. Возьмите долю из отчёта о реализации за прошлый месяц.",
    "tax": "Налог в процентах от цены. Для УСН «доходы» это ставка налога, для других режимов уточните у бухгалтера.",
    "ads": "Реклама (ДРР): расходы на продвижение в процентах от выручки. Возьмите среднее за последние месяцы.",
    "misc": "Всё, что не попало в другие поля: подписка Premium, штрафы, платные отзывы, хранение. Баллы за скидки сюда НЕ вписывайте: это компенсация от Ozon, а не расход.",
    "returns": "Сколько вы теряете на невыкупах, отменах и возвратах в процентах от цены проданного товара. Это не процент выкупа. Оценка: доля невыкупов × (логистика + обратная логистика) / цена. При выкупе 92–95% подойдёт 2%, при 80% закладывайте 5–8%.",
    "logistics_share": "0% = минимальный тариф логистики Ozon для товара, 100% = максимальный, 50% = середина. 100% даёт самый осторожный расчёт. Реальная логистика обычно ниже максимума: подберите значение по отчёту Ozon за прошлый месяц.",
    "target_margin": "Какую маржу вы хотите получить с каждого товара после всех расходов.",
}
MIN_DENOM = 0.10


def params_path(config):
    return Path(config.DB_PATH).with_name("unit_plan_sku.json")


def logistics_for(card, share):
    high = _f(card.get("logistics"))
    low = _f(card.get("logistics_min"))
    if low <= 0 or low > high:
        low = high
    return low + (high - low) * min(max(share, 0.0), 100.0) / 100.0


def scratch_rows(catalog, live, p, only_stock=True):
    rows, skipped = [], []
    pct = _f(p["acq"]) + _f(p["tax"]) + _f(p["ads"]) + _f(p["misc"]) + _f(p["returns"])
    target = _f(p["target_margin"])
    for offer in sorted(catalog):
        item = catalog[offer]
        if only_stock and item["stock"] <= 0:
            continue
        if item["cost"] <= 0:
            skipped.append((offer, "нет себестоимости"))
            continue
        card = live.get(offer)
        if not card or _f(card.get("price")) <= 0:
            skipped.append((offer, "нет цены из Ozon"))
            continue
        if card.get("commission") is None:
            skipped.append((offer, "Ozon не вернул комиссию"))
            continue
        logistics = logistics_for(card, _f(p["logistics_share"]))
        if logistics <= 0:
            skipped.append((offer, "Ozon не вернул логистику"))
            continue
        price, cost, comm = _f(card["price"]), item["cost"], _f(card["commission"])
        rates = comm + pct
        margin = (price * (1 - rates / 100.0) - logistics - cost) / price * 100.0
        denom0, denom_t = 1 - rates / 100.0, 1 - (rates + target) / 100.0
        target_price = (cost + logistics) / denom_t if denom_t >= MIN_DENOM else None
        rows.append({
            "offer_id": offer, "stock": item["stock"], "price": price, "cost": cost, "commission": comm,
            "logistics": logistics, "rates": rates, "margin": margin, "diff": margin - target,
            "break_even": (cost + logistics) / denom0 if denom0 >= MIN_DENOM else None,
            "target_price": target_price,
            "change_pct": (target_price / price - 1) * 100.0 if target_price else None,
            "index": card.get("index", "")})
    rows.sort(key=lambda r: -r["diff"])
    return rows, skipped


def load_catalog(config):
    from .base_price_apply import read_db_costs
    from .readonly_db import open_readonly

    costs = read_db_costs(config.DB_PATH, date.today().isoformat())
    conn = open_readonly()
    stock = {}
    try:
        cur = conn.cursor()
        cur.execute("SELECT sku, offer_id FROM products WHERE offer_id IS NOT NULL AND offer_id != ''")
        pairs = []
        for sku, offer in cur.fetchall():
            try:
                pairs.append((int(sku), str(offer)))
            except (TypeError, ValueError):
                continue
        try:
            cur.execute("SELECT MAX(date) FROM stock_daily")
            last = (cur.fetchone() or [None])[0]
            if last:
                cur.execute("SELECT sku, fbo_present + fbs_present FROM stock_daily WHERE date = ?", (last,))
                stock = {int(s): int(_f(q)) for s, q in cur.fetchall() if s is not None}
        except Exception:
            stock = {}
    finally:
        conn.close()
    return {offer: {"sku": sku, "cost": float(costs.get(sku, 0.0)), "stock": stock.get(sku, 0)}
            for sku, offer in pairs}


def render(config):
    import pandas as pd
    import streamlit as st

    st.divider()
    st.subheader("Расчёт по каждому SKU «с нуля»")
    st.caption("История продаж не используется. Комиссия, логистика и цена читаются из Ozon, себестоимость из базы "
               "Пульта, остальные расходы вы задаёте в процентах от цены. Значения по умолчанию ориентировочные.")
    if "us_acq" not in st.session_state:
        saved = {}
        try:
            saved = json.loads(params_path(config).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        for key, _label, _step in LABELS:
            st.session_state[f"us_{key}"] = float(saved.get(key, DEFAULTS[key]))
    cols = st.columns(3)
    for i, (key, label, step) in enumerate(LABELS):
        high = 100.0 if key == "logistics_share" else 60.0
        cols[i % 3].number_input(label, min_value=0.0, max_value=high, step=step, key=f"us_{key}", help=HELP[key])
    params = {key: st.session_state[f"us_{key}"] for key, _l, _s in LABELS}
    if st.button("Сохранить значения для расчёта цен", key="us_save"):
        try:
            params_path(config).write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")
            st.success("Сохранено.")
        except OSError as exc:
            st.error(f"Не удалось сохранить: {exc}")
    try:
        catalog = load_catalog(config)
    except Exception:
        st.error("Не удалось прочитать каталог из базы.")
        st.code(traceback.format_exc(), language="text")
        return
    only_stock = st.checkbox("Только товары с остатком на складе", value=True, key="us_stock")
    if st.button("Взять цены, комиссии и логистику из Ozon (1–2 минуты)", key="us_read"):
        offers = sorted(o for o, i in catalog.items() if i["cost"] > 0 and (i["stock"] > 0 or not only_stock))
        with st.spinner(f"Читаю {len(offers)} товаров в Ozon..."):
            try:
                from .base_price_apply import read_cards
                from .ozon_client import OzonClient
                st.session_state["us_live"] = read_cards(OzonClient(), offers)
            except Exception:
                st.error("Не удалось прочитать данные из Ozon.")
                st.code(traceback.format_exc(), language="text")
    live = st.session_state.get("us_live")
    if not live:
        st.info("Нажмите кнопку, чтобы прочитать цены, комиссии и логистику из Ozon.")
        return
    rows, skipped = scratch_rows(catalog, live, params, only_stock)
    if not rows:
        st.warning(f"Нет товаров для расчёта. Пропущено: {len(skipped)}.")
        return
    margins = sorted(r["margin"] for r in rows)
    target = params["target_margin"]
    near = sum(1 for r in rows if abs(r["diff"]) <= 1)
    low = sum(1 for r in rows if r["diff"] < -1)
    high = sum(1 for r in rows if r["diff"] > 1)
    one, two, three, four = st.columns(4)
    one.metric("Товаров", len(rows), f"пропущено {len(skipped)}", delta_color="off")
    two.metric("Медианная маржа", f"{margins[len(margins) // 2]:.1f} %")
    three.metric(f"Около цели ({target:g} ± 1)", f"{near} шт.")
    four.metric("Ниже / выше цели", f"{low} / {high}")
    table = pd.DataFrame([{
        "Артикул": r["offer_id"], "Остаток": r["stock"], "Цена сейчас": round(r["price"]),
        "Себестоимость": round(r["cost"]), "Комиссия, %": round(r["commission"], 1),
        "Логистика": round(r["logistics"]), "Все % расходов": round(r["rates"], 1),
        "Маржа сейчас, %": round(r["margin"], 1), "Разница с целью, п.п.": round(r["diff"], 1),
        "Цена в ноль": round(r["break_even"]) if r["break_even"] else None,
        "Цена под цель": round(r["target_price"]) if r["target_price"] else None,
        "Изменение, %": round(r["change_pct"], 1) if r["change_pct"] is not None else None,
        "Индекс цены": r["index"]} for r in rows])
    st.dataframe(table, width="stretch", hide_index=True)
    st.download_button("Скачать таблицу (CSV)", table.to_csv(index=False).encode("utf-8-sig"),
                       "unit_plan_sku.csv", "text/csv")
    if skipped:
        with st.expander(f"Пропущено товаров: {len(skipped)}"):
            st.dataframe(pd.DataFrame(skipped, columns=["Артикул", "Причина"]), width="stretch", hide_index=True)


def load_params(config):
    try:
        saved = json.loads(params_path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {key: _f(saved.get(key, default)) for key, default in DEFAULTS.items()}


def fixed_logistics(live, share):
    out = {}
    for offer, card in live.items():
        value = logistics_for(card, share)
        if value > 0:
            out[offer] = value
    return out
