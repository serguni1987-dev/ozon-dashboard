# -*- coding: utf-8 -*-
"""Пульт Ozon: запуск одним ярлыком (без PowerShell). Только запускает локальное приложение и Ollama.
Не пишет в БД, Google Sheets и не меняет код проекта."""
import ctypes
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "_logs"
PORT = 8501
URL = "http://localhost:%d" % PORT
OLLAMA_URL = "http://127.0.0.1:11434"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TITLE = "Пульт Ozon"


def say(text, error=False):
    try:
        ctypes.windll.user32.MessageBoxW(0, text, TITLE, 0x10 if error else 0x30)
    except Exception:
        print(("ОШИБКА: " if error else "ВНИМАНИЕ: ") + text)


LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_ok(url, expect=None, timeout=2):
    try:
        with LOCAL_OPENER.open(url, timeout=timeout) as resp:
            body = resp.read()
            return resp.status == 200 and (expect is None or body.strip() == expect)
    except Exception:
        return False


def port_busy():
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def wait_until(check, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(1)
    return check()


def app_ready():
    return http_ok(URL + "/_stcore/health", b"ok")


def check_network():
    missing = []
    for host in ("oauth2.googleapis.com", "api-seller.ozon.ru"):
        try:
            socket.getaddrinfo(host, 443)
        except OSError:
            missing.append(host)
    if missing:
        say("Нет связи с интернетом или не включён VPN.\n\n"
            "Пульт откроется, но «План действий» может не загрузиться. "
            "Включите VPN, затем в Пульте нажмите «Обновить данные и план».")


def start_ollama():
    if http_ok(OLLAMA_URL):
        return
    try:
        subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except FileNotFoundError:
        say("Программа Ollama (локальный ИИ) не найдена на этом компьютере.\n\n"
            "Пульт откроется, но чат с ИИ работать не будет. Сообщите владельцу.", error=True)
        return
    if not wait_until(lambda: http_ok(OLLAMA_URL), 40):
        say("Ollama не запустилась за 40 секунд.\n\nПульт откроется, но чат с ИИ может не отвечать.", error=True)


def python_exe():
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return str(exe)


def start_app():
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / "pult_web.log", "ab")
    old_path = os.environ.get("PYTHONPATH", "")
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               PYTHONPATH=str(ROOT) + (os.pathsep + old_path if old_path else ""))
    cmd = [python_exe(), "-m", "streamlit", "run", str(ROOT / "unitka" / "web_app.py"),
           "--server.address", "localhost", "--server.port", str(PORT), "--server.headless", "true",
           "--client.toolbarMode", "viewer", "--browser.gatherUsageStats", "false"]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                            creationflags=NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    (LOGS / "pult_web.pid").write_text(str(proc.pid), encoding="utf-8")
    return proc


OK_MARK = LOGS / "last_update_ok.txt"
UPDATE_PS1 = ROOT / "app" / "daily_update.ps1"
FRESH_HOURS = 6


def data_is_fresh():
    try:
        return time.time() - OK_MARK.stat().st_mtime < FRESH_HOURS * 3600
    except OSError:
        return False


def maybe_refresh():
    """Скрыто запускает daily_update.ps1 без репрайсинга, если данные старше FRESH_HOURS."""
    if data_is_fresh() or not UPDATE_PS1.exists():
        return
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / "pult_refresh.log", "ab")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
         "-File", str(UPDATE_PS1), "-SkipRepricer"],
        cwd=str(ROOT), stdout=log, stderr=log, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def main():
    maybe_refresh()
    if app_ready():
        webbrowser.open(URL)
        return 0
    if port_busy():
        if not wait_until(app_ready, 20):
            say("Порт %d занят другой программой, Пульт запустить нельзя.\n\nСообщите владельцу." % PORT, error=True)
            return 1
        webbrowser.open(URL)
        return 0
    check_network()
    start_ollama()
    proc = start_app()
    wait_until(lambda: app_ready() or proc.poll() is not None, 90)
    if not app_ready():
        code = proc.poll()
        say("Пульт не запустился.\n\nСообщите владельцу и покажите файл _logs\\pult_web.log"
            + ("" if code is None else "\n(код завершения: %s)" % code), error=True)
        return 1
    webbrowser.open(URL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
