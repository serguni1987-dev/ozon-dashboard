"""unitka/refresh_sheets.py - обновление листов Google Sheets из текущей базы по кнопке."""
import os
import subprocess
import sys
import time
from pathlib import Path

STEPS = [
    ("План действий", "unitka.calc_action_plan", []),
    ("KPI", "unitka.calc_plan_fact", []),
    ("ПУЛЬТ", "unitka.calc_pulse", []),
    ("ДДС", "unitka.calc_cashflow", []),
    ("ЧЕК-ЛИСТ", "unitka.build_checklist", ["--refresh"]),
]
LOCK_TTL = 900
STEP_TIMEOUT = 240


def build_command(module, args, python=None):
    return [python or sys.executable, "-m", module, *args]


def acquire_lock(path, now=None, ttl=LOCK_TTL):
    now = time.time() if now is None else now
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.exists() and now - path.stat().st_mtime >= ttl:
            path.unlink()
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return True
    except (FileExistsError, OSError):
        return False


def release_lock(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def run_all(project, runner=subprocess.run, lock_path=None, timeout=STEP_TIMEOUT):
    lock_path = lock_path or Path(project) / "app" / ".refresh_sheets.lock"
    if not acquire_lock(lock_path):
        return {"busy": True, "steps": []}
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    steps = []
    try:
        for name, module, args in STEPS:
            try:
                res = runner(
                    build_command(module, args), cwd=str(project), capture_output=True,
                    text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout,
                )
                tail = ((res.stdout or "") + "\n" + (res.stderr or ""))[-1500:]
                steps.append({"name": name, "ok": res.returncode == 0, "tail": tail})
            except subprocess.TimeoutExpired:
                steps.append({"name": name, "ok": False, "tail": "Превышено время ожидания."})
            except Exception as exc:
                steps.append({"name": name, "ok": False, "tail": str(exc)})
    finally:
        release_lock(lock_path)
    return {"busy": False, "steps": steps}


def describe(outcome):
    if outcome["busy"]:
        return "warning", "Обновление уже выполняется. Подождите несколько минут."
    failed = [s["name"] for s in outcome["steps"] if not s["ok"]]
    if not failed:
        return "success", "Листы «План действий», «KPI», «ПУЛЬТ» и «ЧЕК-ЛИСТ» обновлены."
    if len(failed) == len(outcome["steps"]):
        return "error", "Листы не обновились. Проверьте VPN и сообщите разработчику."
    return "warning", "Обновились не все листы. Не обновлено: " + ", ".join(failed) + "."


def details(outcome):
    return "\n\n".join(
        f"[{'OK' if s['ok'] else 'ОШИБКА'}] {s['name']}\n{s['tail']}" for s in outcome["steps"]
    )