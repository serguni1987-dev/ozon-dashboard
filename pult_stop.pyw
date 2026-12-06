# -*- coding: utf-8 -*-
"""Остановка Пульта Ozon (только веб-приложение; Ollama не трогаем)."""
import ctypes
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PID = ROOT / "_logs" / "pult_web.pid"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def say(text):
    try:
        ctypes.windll.user32.MessageBoxW(0, text, "Пульт Ozon", 0x40)
    except Exception:
        print(text)


def main():
    if not PID.exists():
        say("Пульт не запущен (или уже остановлен).")
        return 0
    pid = PID.read_text(encoding="utf-8").strip()
    if pid.isdigit():
        subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    PID.unlink(missing_ok=True)
    say("Пульт остановлен.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
