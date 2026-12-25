"""Повтор сетевых вызовов Google Sheets (например, WinError 10054)."""
import logging
import time

log = logging.getLogger(__name__)


def with_retry(fn, tries: int = 4, pause: float = 2.0):
    def wrapper(*args, **kwargs):
        for attempt in range(1, tries + 1):
            try:
                return fn(*args, **kwargs)
            except OSError as exc:
                if attempt == tries:
                    raise
                log.warning("Google Sheets: сбой сети (%s), повтор %s/%s", exc, attempt, tries - 1)
                time.sleep(pause * attempt)
    wrapper._retry_wrapped = True
    return wrapper


def install() -> None:
    try:
        import gspread
    except ImportError:
        return
    current = gspread.Client.open_by_key
    if not getattr(current, "_retry_wrapped", False):
        gspread.Client.open_by_key = with_retry(current)
