"""Пульт: дополнения к фактической юнит-экономике. Только чтение."""
from __future__ import annotations

import io
import json
import time
import traceback
from pathlib import Path
from statistics import median


def _f(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _key(sku):
    try:
        return int(sku)
    except (TypeError, ValueError):
        return sku


def tax_estimate(profit, income, rate_pct, min_pct):
    return max(_f(income) * _f(min_pct) / 100.0, max(_f(profit), 0.0) * _f(rate_pct) / 100.0)


def target_margin(config):
    try:
        path = Path(config.DB_PATH).with_name("unit_plan.json")
        value = float(json.loads(path.read_text(encoding="utf-8")).get("target_margin", 10.0))
        return value if value > 0 else 10.0
    except (AttributeError, OSError, ValueError, TypeError):
        return 10.0


def load_prices():
    from .readonly_db import open_readonly

    conn = open_readonly()
    try:
        cur = conn.cursor()
        cur.execute("SELECT offer_id, sku, price, marketing_price, old_price FROM current_prices")
        out = {}
        for offer, sku, price, marketing, old in cur.fetchall():
            item = {"price": _f(price), "marketing": _f(marketing), "old": _f(old)}
            if sku is not None:
                out[_key(sku)] = item
            if offer:
                out[str(offer)] = item
        return out
    finally:
        conn.close()


def price_gap_rows(eco, prices, min_units=3):
    rows = []
    for sku, s in (eco.get("skus") or {}).items():
        units, income = _f(s.get("units")), _f(s.get("income"))
        if units < min_units or income <= 0:
            continue
        pr = (prices or {}).get(_key(sku)) or (prices or {}).get(str(s.get("offer_id") or ""))
        if not pr or pr["price"] <= 0:
            continue
        real = income / units
        rows.append({
            "Артикул": s.get("offer_id") or str(sku),
            "Штук": round(units, 1),
            "Цена в Ozon, ₽": round(pr["price"]),
            "Цена для покупателя, ₽": round(pr["marketing"]) if pr["marketing"] > 0 else None,
            "Реальная цена продажи, ₽": round(real),
            "Реальная к цене Ozon, %": round((real / pr["price"] - 1) * 100.0, 1),
            "Прибыль, ₽": round(_f(s.get("profit"))),
        })
    rows.sort(key=lambda r: r["Реальная к цене Ozon, %"])
    return rows


def frozen_rows(catalog, eco, prices=None):
    sold = {_key(sku): _f(s.get("units")) for sku, s in (eco.get("skus") or {}).items()}
    rows = []
    for offer, item in catalog.items():
        stock, cost = _f(item.get("stock")), _f(item.get("cost"))
        if stock <= 0 or cost <= 0 or sold.get(_key(item.get("sku")), 0.0) > 0:
            continue
        row = {"Артикул": offer, "Остаток, шт.": round(stock), "Себестоимость, ₽": round(cost),
               "Заморожено, ₽": round(stock * cost)}
        if prices is not None:
            pr = prices.get(_key(item.get("sku"))) or prices.get(str(offer))
            row["Цена в Ozon, ₽"] = round(pr["price"]) if pr and pr["price"] > 0 else None
        rows.append(row)
    rows.sort(key=lambda r: -r["Заморожено, ₽"])
    return rows


def pareto(eco):
    items = []
    for sku, s in (eco.get("skus") or {}).items():
        income = _f(s.get("income"))
        if income > 0:
            items.append((s.get("offer_id") or str(sku), income, _f(s.get("profit"))))
    items.sort(key=lambda i: -i[1])
    total = sum(i[1] for i in items)
    rows, cum, n80 = [], 0.0, 0
    for name, income, profit in items:
        cum += income
        if not n80 and cum >= total * 0.8 - 1e-9:
            n80 = len(rows) + 1
        rows.append({"Артикул": name, "Выручка, ₽": round(income), "Доля выручки, %": round(income / total * 100.0, 1),
                     "Накопленная доля, %": round(cum / total * 100.0, 1), "Прибыль, ₽": round(profit),
                     "Маржа, %": round(profit / income * 100.0, 1)})
    summary = {"total_income": total, "n_active": len(items), "n80": n80,
               "profit_pos_count": sum(1 for i in items if i[2] > 0),
               "profit_pos_sum": sum(i[2] for i in items if i[2] > 0),
               "loss_sum": -sum(i[2] for i in items if i[2] < 0)}
    return rows, summary


def build_excel(pd, sheets):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name, df in sheets.items():
            if df is not None and len(df):
                df.to_excel(writer, sheet_name=name[:31], index=False)
    return buf.getvalue()


def _cached(st, key, fn, ttl=300):
    hit = st.session_state.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    value = fn()
    st.session_state[key] = (time.time(), value)
    return value


def render_summary(st, eco, t, target, money):
    from .unit_econ_insights import MIN_UNITS
    from .unit_econ_loss import loss_rows

    skus = eco.get("skus") or {}
    active = [s for s in skus.values() if _f(s.get("units")) > 0]
    reliable = [r for r in loss_rows(eco, 10.0, MIN_UNITS) if not r["Мало продаж"]]
    income = _f(t.get("income"))
    parts = {"Комиссия": _f(t["commission"]), "Услуги Ozon": _f(t["svc"]),
             "Себестоимость": _f(t["cogs"]), "Общие расходы": _f(t["overhead"])}
    top = max(parts, key=parts.get)
    one, two, three, four = st.columns(4)
    one.metric("Маржа до налога", f"{t['margin_pct']:.1f} %", f"{t['margin_pct'] - target:+.1f} п.п. к цели {target:g} %")
    two.metric("Надёжно убыточные SKU", f"{len(reliable)}",
               f"потери {money(-sum(r['Прибыль, ₽'] for r in reliable))}", delta_color="off")
    three.metric("Самая тяжёлая статья", top,
                 f"{parts[top] / income * 100:.1f} % выручки" if income > 0 else "", delta_color="off")
    four.metric("SKU с продажами", f"{len(active)} из {len(skus)}")


def render_extra(st, pd, eco, table, loss, config, d_from, d_to, money):
    from .unit_econ_insights import MIN_UNITS
    from .unit_econ_panel import fact_totals

    sheets = {"SKU": table}
    if loss:
        sheets["Убыточные"] = pd.DataFrame(loss)

    with st.expander("Налог и прибыль после налога (оценка)"):
        t = fact_totals(eco)
        rate = st.number_input("Ставка налога с прибыли, %", min_value=0.0, max_value=100.0, value=15.0, step=1.0, key="ue_tax_rate")
        min_pct = st.number_input("Минимальный налог, % выручки", min_value=0.0, max_value=100.0, value=1.0, step=0.5, key="ue_tax_min")
        tax = tax_estimate(t["profit"], t["income"], rate, min_pct)
        after = t["profit"] - tax
        one, two, three = st.columns(3)
        one.metric("Налог (оценка)", money(tax))
        two.metric("Прибыль после налога", money(after))
        three.metric("Маржа после налога", f"{after / t['income'] * 100:.1f} %" if t["income"] > 0 else "-")
        st.caption("Налог считается как большее из двух: минимальный налог с выручки и ставка с положительной прибыли за весь период. "
                   "Это оценка по итогам периода, не по отдельным SKU. Ставку и режим уточните у бухгалтера.")

    prices = None
    try:
        prices = _cached(st, "ue_prices", load_prices)
    except Exception:
        st.error("Не удалось прочитать текущие цены.")
        st.code(traceback.format_exc(), language="text")

    with st.expander("Цены: Ozon против реальных продаж"):
        if prices is None:
            st.info("Цены недоступны.")
        else:
            gap = price_gap_rows(eco, prices, MIN_UNITS)
            if not gap:
                st.info(f"Нет SKU с продажами от {MIN_UNITS} штук и ценой в Ozon.")
            else:
                gdf = pd.DataFrame(gap)
                sheets["Цены"] = gdf
                one, two = st.columns(2)
                one.metric("Типичное расхождение", f"{median(r['Реальная к цене Ozon, %'] for r in gap):+.1f} %")
                two.metric("SKU, где реальная цена ниже на 20 % и более", f"{sum(1 for r in gap if r['Реальная к цене Ozon, %'] <= -20)} из {len(gap)}")
                st.caption("Реальная цена продажи = выручка за период / штуки. Если она сильно ниже цены в Ozon, причин две: акции и скидки или недавнее повышение цены (в период входят продажи по старым ценам). "
                           "Чтобы отделить их, выберите «Последние 30 дней» или «Прошлый месяц»: чем свежее период, тем меньше влияние старых цен.")
                st.dataframe(gdf, width="stretch", hide_index=True)

    with st.expander("Товары без продаж: замороженные деньги"):
        try:
            catalog = _cached(st, "ue_catalog", lambda: __import__("unitka.unit_econ_sku", fromlist=["load_catalog"]).load_catalog(config))
        except Exception:
            catalog = None
            st.error("Не удалось прочитать остатки и себестоимость.")
            st.code(traceback.format_exc(), language="text")
        if catalog is not None:
            frozen = frozen_rows(catalog, eco, prices)
            total_stock = sum(_f(i.get("stock")) * _f(i.get("cost")) for i in catalog.values() if _f(i.get("cost")) > 0)
            fsum = sum(r["Заморожено, ₽"] for r in frozen)
            one, two, three = st.columns(3)
            one.metric("SKU без продаж на складе", f"{len(frozen)}")
            two.metric("Заморожено по себестоимости", money(fsum))
            three.metric("Доля от всех остатков", f"{fsum / total_stock * 100:.0f} %" if total_stock > 0 else "-")
            st.caption(f"Остатки на последнюю дату, товары без продаж за {d_from:%d.%m.%Y} - {d_to:%d.%m.%Y}. Берутся SKU с известной себестоимостью.")
            if frozen:
                fdf = pd.DataFrame(frozen)
                sheets["Без продаж"] = fdf
                st.dataframe(fdf, width="stretch", hide_index=True)

    with st.expander("Вклад SKU: выручка и прибыль"):
        rows, sm = pareto(eco)
        if not rows:
            st.info("Нет SKU с выручкой за период.")
        else:
            one, two, three, four = st.columns(4)
            one.metric("SKU с выручкой", f"{sm['n_active']}")
            two.metric("SKU дают 80 % выручки", f"{sm['n80']}")
            three.metric("Прибыльных SKU", f"{sm['profit_pos_count']}", money(sm["profit_pos_sum"]), delta_color="off")
            four.metric("Сумма убытков по SKU", money(sm["loss_sum"]))
            pdf = pd.DataFrame(rows)
            sheets["Вклад SKU"] = pdf
            st.dataframe(pdf.head(30), width="stretch", hide_index=True)
            st.caption("Показаны 30 крупнейших SKU по выручке, полный список в выгрузке Excel.")

    try:
        import openpyxl  # noqa: F401
    except ImportError:
        st.caption("Для выгрузки в Excel установите библиотеку: py -m pip install openpyxl")
        return
    st.download_button("Скачать все таблицы страницы (Excel)", build_excel(pd, sheets),
                       f"unit_fact_{d_from}_{d_to}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="ue_xlsx")
