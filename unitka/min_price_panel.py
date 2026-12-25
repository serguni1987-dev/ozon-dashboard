"""Пульт: страница «Ограничение в акциях». Расчёт и запись идут через min_price_writer и min_price_timer."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

WRITER = "unitka.min_price_writer"
TIMER = "unitka.min_price_timer"
WRITE_CONFIRM = "WRITE-MIN-PRICE"
RENEW_CONFIRM = "RENEW-TIMER"
PREVIEW_TTL = 30 * 60
RENEW_DAYS = "31"
ROW = re.compile(r"(\S+): price (\d+), old_price (\d+), min_price (\d+) -> (\d+)")
SOONEST = re.compile(r"Soonest expiry: (\S+) until (\S+)")


def run_module(module, args, cwd, timeout=900):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    res = subprocess.run([sys.executable, "-m", module, *args], cwd=str(cwd), capture_output=True,
                         text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
    return res.returncode, (res.stdout or "") + "\n" + (res.stderr or "")


def parse_preview(output):
    rows, skipped = [], 0
    for line in output.splitlines():
        match = ROW.search(line)
        if match:
            offer, price, _old, old_min, new = match.groups()
            rows.append({"offer": offer, "price": int(price), "old_min": int(old_min), "new": int(new)})
        elif ": skipped, " in line:
            skipped += 1
    return rows, skipped


def soonest(timer_output):
    match = SOONEST.search(timer_output)
    return f"{match.group(1)} до {match.group(2)}" if match else ""


def preview(cwd):
    folder = Path(cwd) / "_logs"
    folder.mkdir(exist_ok=True)
    inactive = folder / "min_price_inactive.json"
    inactive.unlink(missing_ok=True)
    trc, tout = run_module(TIMER, ["--renew-within", RENEW_DAYS, "--inactive-out", str(inactive)], cwd)
    include = ["--include-file", str(inactive)] if trc == 0 and inactive.exists() else []
    rc, out = run_module(WRITER, ["--scope", "all", *include], cwd)
    rows, skipped = parse_preview(out)
    return {"rows": rows, "skipped": skipped, "writer_ok": rc == 0 or "Nothing to send" in out,
            "writer_out": out, "timer_ok": trc == 0, "timer_out": tout, "include": include,
            "at": time.time()}


def apply(state, cwd):
    steps = []
    if state["rows"]:
        rc, out = run_module(WRITER, ["--scope", "all", "--apply", "--confirm", WRITE_CONFIRM,
                                      "--expect", str(len(state["rows"])), *state.get("include", [])], cwd)
        steps.append(("Запись порогов", rc, out))
        if rc != 0:
            return steps
    rc, out = run_module(TIMER, ["--renew-within", RENEW_DAYS, "--apply", "--confirm", RENEW_CONFIRM], cwd)
    steps.append(("Продление срока 30 дней", rc, out))
    return steps


def render(config):
    import pandas as pd
    import streamlit as st

    st.title("Ограничение в акциях")
    st.write("Ограничение для акций считается и записывается на странице «Базовая цена», блок «Первый запуск». "
             "Ozon учитывает ограничение 30 дней, поэтому его нужно продлевать: это делается здесь.")

    st.subheader("Продлить срок действия ограничения")
    if st.button("Проверить сроки"):
        with st.spinner("Читаю сроки в Ozon..."):
            rc, out = run_module(TIMER, ["--renew-within", RENEW_DAYS], config.PROJECT)
        st.session_state["mp_timer"] = {"rc": rc, "out": out}
    timer_state = st.session_state.get("mp_timer")
    if timer_state:
        line = next((x for x in timer_state["out"].splitlines() if "Timer ok:" in x), "")
        if timer_state["rc"] != 0:
            st.error("Не удалось прочитать сроки. Покажите подробности разработчику.")
        else:
            text = line.split(" - ", 1)[-1]
            m_due = re.search(r"(?:to renew|время обновления|для продления)[^:]*:\s*(\d+)", line)
            m_off = re.search(r"(?:inactive|неактив\w*):\s*(\d+)", line)
            if m_due and m_off:
                text = (f"Срок истекает в ближайшие {RENEW_DAYS} день: {m_due.group(1)} SKU. "
                        f"Неактивных: {m_off.group(1)}.")
            st.write(text)
            when = soonest(timer_state["out"])
            if when:
                art, _, until = when.partition(" до ")
                day = until[:10].split("-")
                shown = ".".join(reversed(day)) if len(day) == 3 else until
                st.caption(f"Ближайшее окончание срока: {art}, {shown}.")
        with st.expander("Подробности для разработчика (сроки)"):
            st.code(timer_state["out"][-3000:], language="text")
        ok_renew = st.checkbox("Я проверил сроки, продлить в Ozon", key="mp_renew_ok")
        if st.button("Продлить срок на 30 дней", disabled=timer_state["rc"] != 0 or not ok_renew):
            with st.spinner("Продлеваю срок в Ozon..."):
                rc, out = run_module(TIMER, ["--renew-within", RENEW_DAYS, "--apply", "--confirm", RENEW_CONFIRM],
                                     config.PROJECT)
            st.session_state.pop("mp_timer", None)
            (st.success if rc == 0 else st.error)("Продление срока: " + ("готово" if rc == 0 else "ошибка"))
            with st.expander("Продление: подробности"):
                st.code(out[-3000:], language="text")

    st.divider()
    st.subheader("Где менять ограничение")
    st.info("Ограничение для акций записывается вместе с ценой на странице «Базовая цена», «Первый запуск»: "
            "там один расчёт по плановой юнит-экономике (или с уточнением фактом). Здесь можно только продлить срок.")
