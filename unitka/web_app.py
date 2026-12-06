import datetime
import os
import re
import sqlite3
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
from unitka import checklist, config, freshness
from unitka.ai_sql_safety import get_schema, read_query
from unitka.calc_action_plan import build_tasks

st.set_page_config(page_title="Пульт Ozon AI", layout="wide")
MODEL = config.AI_MODEL
KEEP_ALIVE = "1h"
CHECKLIST_PATH = str(Path(config.DB_PATH).with_name("checklist.db"))
LAST_OK = Path(config.PROJECT) / "_logs" / "last_update_ok.txt"

# Порядок важности и подписи правил плана действий (суммы разных видов не складываются).
RULES = {
    "negative_margin": (0, "Отрицательная маржа", "Убыток за 30 дней"),
    "price_below_min": (0, "Цена ниже расчётного порога", "Ценовой разрыв на остатке (не денежный убыток)"),
    "out_of_stock": (1, "Нет в наличии", "Упущенная выручка за неделю (оценка, не прибыль)"),
    "dead_stock": (2, "Неликвид", "Капитал в товаре (не убыток)"),
}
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


def open_readonly():
    conn = sqlite3.connect(Path(config.DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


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
        tasks = build_tasks(conn.cursor())
        fresh = freshness.collect(conn)
    finally:
        conn.close()
    plain = [{"rule_id": t.rule_id, "sku": str(t.sku), "offer_id": t.offer_id or "", "problem": t.problem,
              "action": t.action, "effect": float(t.money_impact)} for t in tasks]
    return plain, fresh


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


def render_task(task, record, now):
    state = checklist.effective_state(record, now)
    key = f"{task['rule_id']}|{task['sku']}"
    left, right = st.columns([5, 4])
    with left:
        st.markdown(f"**{task['offer_id'] or task['sku']}** · {task['problem']}")
        st.caption(f"{task['action']} · {money(task['effect'])}")
    with right:
        st.caption(STATE_LABEL.get(state, state))
        cols = st.columns(3)
        for col, (label, status) in zip(cols, (("В работу", checklist.IN_PROGRESS),
                                              ("Сделано", checklist.DONE),
                                              ("Не актуально", checklist.DISMISSED))):
            if col.button(label, key=f"{status}|{key}", disabled=(state == status)):
                checklist.set_status(CHECKLIST_PATH, task["rule_id"], task["sku"], status)
                st.rerun()


def render_today():
    st.title("Сегодня")
    st.caption(f"{datetime.datetime.now():%d.%m.%Y %H:%M} · последний успешный запуск обновления: {last_success_text()}")
    if st.button("Пересчитать сейчас"):
        load_today.clear()
        st.rerun()
    try:
        tasks, fresh = load_today(revision())
    except Exception as exc:
        st.error("Не удалось прочитать базу или посчитать задачи.")
        st.code(str(exc), language="text")
        return
    render_freshness(fresh)

    now = datetime.datetime.now()
    records = checklist.get_all(CHECKLIST_PATH)
    visible = []
    for t in tasks:
        state = checklist.effective_state(records.get((t["rule_id"], t["sku"])), now)
        if state in (checklist.DISMISSED, checklist.DONE):
            continue
        visible.append(t)

    st.subheader("Что требует внимания")
    sums = {rid: sum(t["effect"] for t in visible if t["rule_id"] == rid) for rid in RULES}
    cols = st.columns(len(RULES))
    for col, (rid, (_, title, kind)) in zip(cols, RULES.items()):
        count = len([t for t in visible if t["rule_id"] == rid])
        col.metric(title, f"{count} шт.")
        col.caption(f"{money(sums[rid])} · {kind}")
    st.caption("Суммы разных видов не складываются: у них разный смысл и периоды; товары могут повторяться. "
               "Задачи считаются по настройкам по умолчанию, без листа НАСТРОЙКИ в Google Sheets.")

    if not visible:
        st.success("Открытых задач нет.")
    for rid, (_, title, _) in sorted(RULES.items(), key=lambda kv: kv[1][0]):
        group = sorted((t for t in visible if t["rule_id"] == rid), key=lambda t: -t["effect"])
        if not group:
            continue
        st.markdown(f"#### {title} · {len(group)}")
        show_all = st.checkbox(f"Показать все ({len(group)})", key=f"all|{rid}") if len(group) > 8 else True
        for task in group if show_all else group[:8]:
            render_task(task, records.get((task["rule_id"], task["sku"])), now)

    others = [t for t in visible if t["rule_id"] not in RULES]
    if others:
        st.markdown(f"#### Прочее · {len(others)}")
        for task in others[:8]:
            render_task(task, records.get((task["rule_id"], task["sku"])), now)

    closed = [t for t in tasks if checklist.effective_state(records.get((t["rule_id"], t["sku"])), now)
              in (checklist.DONE, checklist.DISMISSED)]
    if closed:
        with st.expander(f"Закрытые задачи: {len(closed)}"):
            for t in closed:
                rec = records.get((t["rule_id"], t["sku"]), {})
                st.write(f"{t['offer_id'] or t['sku']} · {t['problem']} · {STATE_LABEL.get(rec.get('status'), '')}"
                         f" ({rec.get('updated_at', '')})")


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
    page = st.radio("Раздел", ["Сегодня", "Чат с данными"], key="page")
if page == "Сегодня":
    render_today()
    st.stop()

st.title("ИИ-Директор магазина VIVA HOME")
st.caption("SQL ограничен проверяемыми колонками. Прибыль, налоги и цены этим чатом не подтверждаются.")
with st.sidebar:
    st.header("План действий")
    if st.button("Обновить данные и план"):
        load_action_plan.clear()
        get_db_schema.clear()
        execute_sql.clear()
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
            path = folder / (uuid.uuid4().hex + ".xlsx")
            path.write_bytes(uploaded.getbuffer())
            with st.spinner("Импорт Excel..."):
                result = subprocess.run(
                    [sys.executable, "-m", "unitka.load_sales_xlsx", "--file", str(path)],
                    cwd=str(config.PROJECT), capture_output=True, text=True,
                    encoding="utf-8", errors="replace",
                    env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                )
            if result.returncode:
                st.error(result.stderr or result.stdout or "Ошибка импорта.")
            else:
                execute_sql.clear()
                get_db_schema.clear()
                load_today.clear()
                st.success("Импорт завершён. План в Sheets обновляется отдельно.")
        except Exception as exc:
            st.error(f"Ошибка импорта: {exc}")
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
