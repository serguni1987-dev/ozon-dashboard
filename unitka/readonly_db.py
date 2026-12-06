import sqlite3

from . import config
from .ai_sql_safety import open_readonly as _open_readonly


def open_readonly():
    conn = _open_readonly(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn
