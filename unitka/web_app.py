import datetime
import os
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

import gspread
import ollama
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials
from unitka import actions_watch, checklist, config, freshness, limit_deadline, seller_cancels, today_view, upload_summary
from unitka.readonly_db import open_readonly
from unitka import refresh_sheets
from unitka import min_price_panel
from unitka import base_price_panel
from unitka import actions_panel
from unitka import unit_econ_panel
from unitka.ai_sql_safety import get_schema, read_query

st.set_page_config(page_title="Пульт Ozon AI", layout="wide")
MODEL = config.AI_MODEL
KEEP_ALIVE = "1h"
CHECKLIST_PATH = str(Path(config.DB_PATH).with_name("checklist.db"))
LAST_OK = Path(config.PROJECT) / "_logs" / "last_update_ok.txt"

STATE_LABEL = {
    checklist.NEW: "🆕 Новая",
    checklist.IN_PROGRESS: "🔧 В работе",
    checklist.DONE: "✅ Сделано",
    checklist.DISMISSED: "🚫 Не актуально",
    checklist.RETURNED: "↩️ Вернулась после «сделано»",
}


def revision():
    paths = [Path(config.DB_PATH), Path(str(config.DB_PATH) + "-wal")]
    return tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size)
                 if p.exists() else (str(p), 0, 0) for p in paths)


def money(value):
    return f"{value:,.0f} ₽".replace(",", " ")


@st.cache_resource
def warm_up(model):
    """Один раз за запуск «Пульта»: загрузить модель в память, чтобы первый вопрос не ждал минуты."""
    def _run():
        try:
            ollama.generate(model=model, prompt="", keep_alive=KEEP_ALIVE)
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()
    return True


@st.cache_data(ttl=300, max_entries=2, show_spinner="Считаю задачи и проверяю свежесть данных...")
def load_today(db_revision):
    conn = open_readonly()
    try:
        tasks, passports = today_view.load_snapshot(conn.cursor())
        fresh = freshness.collect(conn)
    finally:
        conn.close()
    return tasks, passports, fresh


@st.cache_data(ttl=300, max_entries=2, show_spinner=False)
def load_limit_deadline(db_revision):
    conn = open_readonly()
    try:
        return limit_deadline.summary(conn, datetime.datetime.now(datetime.timezone.utc))
    finally:
        conn.close()


@st.cache_data(ttl=300, max_entries=2, show_spinner=False)
def load_seller_cancels(db_revision):
    conn = open_readonly()
    try:
        return seller_cancels.summary(conn, datetime.date.today())
    finally:
        conn.close()


@st.cache_data(ttl=300, max_entries=2, show_spinner=False)
def load_actions_watch(db_revision):
    conn = open_readonly()
    try:
        return actions_watch.summary(conn, datetime.datetime.now(datetime.timezone.utc))
    finally:
        conn.close()


def last_success_text():
    try:
        stamp = datetime.datetime.fromtimestamp(LAST_OK.stat().st_mtime)
    except OSError:
        return "нет данных о последнем успешном запуске"
    hours = (datetime.datetime.now() - stamp).total_seconds() / 3600
    return f"{stamp:%d.%m.%Y %H:%M} ({hours:.0f} ч назад)"


def render_freshness(items):
    counts = freshness.summary(items)
    problems = counts[freshness.STALE] + counts[freshness.OLD]
    with st.expander(f"Свежесть данных: проблемных источников {problems} из {len(items)}", expanded=problems > 0):
        df = pd.DataFrame([{
            "Источник": it["name"],
            "Статус": freshness.STATUS_TEXT[it["status"]],
            "Период данных": (f"{it['period_from']} – {it['period_to']}" if it["period_from"] else it["period_to"]),
            "Загружено": it["loaded_at"],
            "Когда": it["age"],
            "Тип": it["mode"],
            "Комментарий": it["note"],
        } for it in items])
        st.dataframe(df, width="stretch", hide_index=True)
        st.caption("Статус считается по датам внутри базы. Источники «вручную» нужно обновлять самому.")


def passport_line(p):
    parts = []
    if p.get("stock") is not None:
        parts.append(f"остаток {int(p['stock'])} шт.")
    if p.get("price"):
        parts.append(f"цена {money(p['price'])}")
    if p.get("min_price"):
        parts.append(f"порог {money(p['min_price'])}")
    if p.get("sold_14d") is not None:
        parts.append(f"продано за 14 дн.: {int(p['sold_14d'])} шт.")
    if p.get("days_no_sales"):
        parts.append(f"без продаж {int(p['days_no_sales'])} дн.")
    return " · ".join(parts)


def render_card(card, record, now):
    state = checklist.effective_state(record, now)
    key = f"{today_view.CARD_RULE}|{card['sku']}"
    with st.container(border=True):
        left, right = st.columns([6, 4])
        with left:
            st.markdown(f"**{card['offer_id']}**")
            line = passport_line(card["passport"])
            if line:
                st.caption(line)
            for t in card["tasks"]:
                st.markdown(f"- {t['problem']}")
                st.caption(f"{t['action']} · {money(t['effect'])} ({today_view.KIND.get(t['rule_id'], 'оценка')})")
            for note in card["notes"]:
                st.warning(note)
        with right:
            st.caption(STATE_LABEL.get(state, state))
            cols = st.columns(3)
            for col, (label, status) in zip(cols, (("В работу", checklist.IN_PROGRESS),
                                                  ("Сделано", checklist.DONE),
                                                  ("Не актуально", checklist.DISMISSED))):
                if col.button(label, key=f"{status}|{key}", disabled=(state == status)):
                    checklist.set_status(CHECKLIST_PATH, today_view.CARD_RULE, card["sku"], status)
                    st.rerun()


def render_today():
    st.title("Сегодня")
    st.caption(f"{datetime.datetime.now():%d.%m.%Y %H:%M} · последний успешный запуск обновления: {last_success_text()}")
    if st.button("Пересчитать сейчас"):
        load_today.clear()
        st.rerun()
    try:
        tasks, passports, fresh = load_today(revision())
    except Exception as exc:
        st.error("Не удалось прочитать базу или посчитать задачи.")
        st.code(str(exc), language="text")
        return
    render_freshness(fresh)
    try:
        deadline = load_limit_deadline(revision())
    except Exception:
        deadline = None
    if deadline:
        getattr(st, deadline["level"])(deadline["text"])
    try:
        cancels = load_seller_cancels(revision())
    except Exception:
        cancels = None
    if cancels:
        getattr(st, cancels["level"])(cancels["text"])
    try:
        watch = load_actions_watch(revision())
    except Exception:
        watch = None
    if watch:
        getattr(st, watch["level"])(watch["text"])

    now = datetime.datetime.now()
    records = checklist.get_all(CHECKLIST_PATH)
    cards = today_view.group_by_sku(tasks, passports)

    def card_state(card):
        return checklist.effective_state(records.get((today_view.CARD_RULE, card["sku"])), now)

    open_cards = [c for c in cards if card_state(c) not in (checklist.DONE, checklist.DISMISSED)]
    closed_cards = [c for c in cards if c not in open_cards]

    st.subheader(f"Что требует внимания: товаров {len(open_cards)}")
    rules_order = ["negative_margin", "price_below_min", "price_below_full", "out_of_stock", "dead_stock"]
    cols = st.columns(len(rules_order))
    for col, rid in zip(cols, rules_order):
        found = [t for c in open_cards for t in c["tasks"] if t["rule_id"] == rid]
        col.metric(today_view.TITLE[rid], f"{len(found)} шт.")
        col.caption(f"{money(sum(t['effect'] for t in found))} · {today_view.KIND[rid]}")
    st.caption("Суммы разных видов не складываются: у них разный смысл и периоды. «Ценовой разрыв» считается "
               "по текущему остатку (часто 1 шт.). Задачи считаются по настройкам по умолчанию, "
               "без листа НАСТРОЙКИ в Google Sheets.")

    if not open_cards:
        st.success("Открытых задач нет.")
    show_all = st.checkbox(f"Показать все карточки ({len(open_cards)})", key="all_cards") if len(open_cards) > 15 else True
    for card in open_cards if show_all else open_cards[:15]:
        render_card(card, records.get((today_view.CARD_RULE, card["sku"])), now)

    if closed_cards:
        with st.expander(f"Закрытые карточки: {len(closed_cards)}"):
            for c in closed_cards:
                rec = records.get((today_view.CARD_RULE, c["sku"]), {})
                st.write(f"{c['offer_id']} · {STATE_LABEL.get(rec.get('status'), '')} ({rec.get('updated_at', '')})")


@st.cache_data(ttl=300, max_entries=4)
def load_action_plan(sheet_id, credentials_path):
    creds = Credentials.from_service_account_file(
        credentials_path,
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
    )
    client = gspread.authorize(creds)
    client.set_timeout((10, 60))
    rows = client.open_by_key(sheet_id).worksheet(
        "План действий").get_all_values()
    plan = []
    for row in rows[2:]:
        if len(row) < 6 or not row[3].strip():
            continue
        amount = re.sub(r"[\s₽]", "", row[5]).replace(",", ".")
        effect = float(amount)
        plan.append({"problem": row[3], "action": row[4], "effect": effect})
        if len(plan) == 5:
            break
    return plan


@st.cache_data(ttl=60, max_entries=8)
def get_db_schema(db_revision):
    return get_schema(config.DB_PATH)


@st.cache_data(ttl=60, max_entries=100, show_spinner=False)
def execute_sql(sql, db_revision):
    rows = read_query(config.DB_PATH, sql, max_rows=100, seconds=2.0)
    return pd.DataFrame(rows)


def render_message(message):
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if "sql" in message:
            with st.expander("SQL и диагностика"):
                st.code(message["sql"], language="sql")
                if message.get("error"):
                    st.code(message["error"], language="text")
        if "data" in message:
            df = message["data"]
            st.dataframe(df, width="stretch")
            numeric = list(df.select_dtypes(include="number").columns)
            if "date" in df.columns and numeric:
                try:
                    chart = df[["date"] + numeric].copy()
                    chart["date"] = pd.to_datetime(chart["date"], errors="raise")
                    st.line_chart(chart.sort_values("date").set_index("date"))
                except Exception as exc:
                    st.warning(f"График не построен: {exc}")


warm_up(MODEL)
with st.sidebar:
    page = st.radio("Раздел", ["Сегодня", "Ограничение в акциях", "Базовая цена", "Акции Ozon", "Юнит-экономика", "Чат с данными"], key="page")
if page == "Сегодня":
    render_today()
    st.stop()
if page == "Ограничение в акциях":
    min_price_panel.render(config)
    st.stop()
if page == "Базовая цена":
    base_price_panel.render(config)
    st.stop()
if page == "Акции Ozon":
    actions_panel.render(config)
    st.stop()
if page == "Юнит-экономика":
    unit_econ_panel.render(config)
    st.stop()

st.title("ИИ-Директор магазина VIVA HOME")
st.caption("SQL ограничен проверяемыми колонками. Прибыль, налоги и цены этим чатом не подтверждаются.")
with st.sidebar:
    st.header("План действий")
    if st.button("Обновить данные и план"):
        load_action_plan.clear()
        get_db_schema.clear()
        execute_sql.clear()
    if st.button("Обновить листы (план, KPI, ПУЛЬТ, ДДС, чек-лист)"):
        with st.spinner("Обновляю листы, это займёт 1–3 минуты..."):
            outcome = refresh_sheets.run_all(config.PROJECT)
        load_action_plan.clear()
        load_today.clear()
        execute_sql.clear()
        level, text = refresh_sheets.describe(outcome)
        getattr(st, level)(text)
        if level != "success":
            with st.expander("Подробности для разработчика"):
                st.code(refresh_sheets.details(outcome), language="text")
    st.caption("Пересчитывает листы из текущей базы. Новые данные Ozon приходят вечерним обновлением.")
    try:
        plan = load_action_plan(config.SHEET_ID, str(config.CREDENTIALS))
        if not plan:
            st.info("В листе нет задач.")
        else:
            st.metric("Сумма оценок эффекта (до 5 задач)",
                      f"{sum(t['effect'] for t in plan):,.0f} ₽")
            st.caption("Эффекты задач могут пересекаться; это не подтверждённый общий убыток.")
            for task in plan:
                with st.expander(task["problem"]):
                    st.write(task["action"])
                    st.write(f"Оценка эффекта: {task['effect']:,.0f} ₽")
    except Exception as exc:
        st.warning("Не удалось прочитать план действий.")
        with st.expander("Причина ошибки плана"):
            st.code(str(exc), language="text")

    st.divider()
    uploaded = st.file_uploader("Файл Ozon .xlsx", type=["xlsx"])
    if uploaded is not None and st.button("Обработать файл"):
        try:
            folder = Path(config.PROJECT) / "app" / "downloads"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / upload_summary.safe_upload_name(uploaded.name, datetime.datetime.now())
            path.write_bytes(uploaded.getbuffer())
            child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            with st.spinner("Загружаю файл и обновляю чек-лист..."):
                result = subprocess.run(
                    [sys.executable, "-m", "unitka.load_sales_xlsx", "--file", str(path)],
                    cwd=str(config.PROJECT), capture_output=True, text=True,
                    encoding="utf-8", errors="replace", env=child_env,
                )
                output = (result.stdout or "") + "\n" + (result.stderr or "")
                summary = upload_summary.parse_import_summary(output)
                today_msk = datetime.datetime.now(ZoneInfo("Europe/Moscow")).date()
                level, text = upload_summary.describe_import(result.returncode, summary, today_msk)
                refresh_note = ""
                if level != "error":
                    execute_sql.clear()
                    get_db_schema.clear()
                    load_today.clear()
                    refresh_note = " Чек-лист обновится вечером."
                    try:
                        refreshed = subprocess.run(
                            [sys.executable, "-m", "unitka.build_checklist", "--refresh"],
                            cwd=str(config.PROJECT), capture_output=True, text=True,
                            encoding="utf-8", errors="replace", env=child_env, timeout=180,
                        )
                        if refreshed.returncode == 0:
                            refresh_note = " Чек-лист обновлён."
                    except Exception:
                        pass
            if level == "error":
                st.error(text)
            elif level == "warn":
                st.warning(text + refresh_note)
            else:
                st.success(text + refresh_note + " План в Sheets обновляется отдельно.")
            if level != "ok":
                with st.expander("Подробности для разработчика"):
                    st.code(output[-3000:], language="text")
        except Exception as exc:
            st.error("Не удалось загрузить файл. Сообщите разработчику.")
            with st.expander("Подробности для разработчика"):
                st.code(str(exc), language="text")
    model = st.text_input("Модель Ollama", value=MODEL).strip()
    if st.button("Очистить историю чата"):
        st.session_state.messages = []

st.session_state.setdefault("messages", [])
for message in st.session_state.messages:
    render_message(message)

try:
    db_revision = revision()
    schema = get_db_schema(db_revision)
    with st.expander("Диагностика: разрешённая схема базы"):
        st.code(schema or "Разрешённые таблицы не найдены.", language="text")
except Exception as exc:
    st.error(f"Не удалось прочитать схему базы: {exc}")
    st.stop()

if question := st.chat_input("Например: покажи компоненты месячного отчёта за октябрь 2026"):
    user_message = {"role": "user", "content": question}
    st.session_state.messages.append(user_message)
    render_message(user_message)
    message = {"role": "assistant", "content": ""}
    try:
        if not schema:
            raise ValueError("В базе нет разрешённых таблиц.")
        today = datetime.datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
        instruction = f"""Ты составляешь один запрос чтения SQLite. Сегодня {today}.
Реальная разрешённая схема:
{schema}
Используй только эти таблицы и реальные столбцы. Не придумывай поля.
Верни только SELECT или WITH ... SELECT, без Markdown и объяснений.
Не используй SELECT *. Для списка используй LIMIT не более 100.
Сохраняй явно указанный пользователем год, даже исторический.
Если год не указан, не добавляй произвольное ограничение текущим годом.
Для временного графика назови поле времени date и отсортируй по нему.
Не соединяй таблицы без известных ключей и гранулярности.
Не считай цену единицы выручкой без подтверждения; не угадывай бизнес-формулы.
Не используй таблицы или показатели, которых нет в схеме.
Числовые компоненты отчёта не являются подтверждённой чистой прибылью.
Не вычисляй прибыль, налоги, минимальные цены и финансовые рекомендации.
ABC содержит перекрывающиеся снимки: выбирай один period, не суммируй периоды.
Если смысла полей недостаточно, верни CANNOT_ANSWER: что нужно уточнить.
"""
        with st.spinner("Составляю запрос..."):
            response = ollama.chat(model=model, options={"temperature": 0}, keep_alive=KEEP_ALIVE, messages=[
                {"role": "system", "content": instruction},
                {"role": "user", "content": question},
            ])
        raw = response["message"]["content"].strip()
        sql = re.sub(r"^```(?:sql|sqlite)?\s*|\s*```$", "", raw, flags=re.I).strip()
        if not re.match(r"^(SELECT|WITH)\b", sql, re.I):
            message["content"] = (raw if raw.startswith("CANNOT_ANSWER") else
                                  "CANNOT_ANSWER: модель не вернула допустимый запрос или отказ.")
        else:
            message["sql"] = sql
            with st.spinner("Читаю данные..."):
                df = execute_sql(sql, db_revision)
            if df.empty:
                message["content"] = "По условиям запроса данных нет. Указанный год не заменялся."
            else:
                message["data"] = df
                message["content"] = "Результат запроса. Финансовый смысл показателей требует проверки."
    except Exception as exc:
        message["content"] = "Запрос не выполнен. Причина указана в диагностике."
        message.setdefault("sql", "Запрос не получен.")
        message["error"] = str(exc)
    st.session_state.messages.append(message)
    render_message(message)
