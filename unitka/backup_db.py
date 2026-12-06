"""unitka/backup_db.py - local backup of ozon.db plus off-laptop copy to Google Drive.

Exit codes: 0 - ok; 1 - local backup failed; 3 - local backup ok, off-laptop copy not made.
"""
import os
import re
import shutil
import sqlite3
import string
import sys
import time
import logging
from datetime import datetime

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(APP_DIR, "app", "ozon.db")
BACKUP_DIR = os.path.join(APP_DIR, "_backups")
KEEP = 7
DRIVE_ROOTS = ("\u041c\u043e\u0439 \u0434\u0438\u0441\u043a", "My Drive")
OFFSITE_FOLDER = "ozon-backups"
NAME_RE = re.compile(r"^ozon_\d{8}_\d{6}\.db$")
PRERUN_DIR_NAME = "prerun"
PRERUN_KEEP = 5
PRERUN_RE = re.compile(r"^ozon_prerun_\d{8}_\d{6}\.db$")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


def prune(directory, keep=KEEP):
    names = sorted((f for f in os.listdir(directory) if NAME_RE.match(f)), reverse=True)
    for old in names[keep:]:
        os.remove(os.path.join(directory, old))
        logger.info("Removed old backup: %s", old)


def discover_candidates():
    found = []
    for letter in string.ascii_uppercase:
        for root in DRIVE_ROOTS:
            path = "%s:\\%s\\%s" % (letter, root, OFFSITE_FOLDER)
            if os.path.isdir(path):
                found.append(path)
    return found


def pick_offsite(candidates):
    if len(candidates) == 1:
        return candidates[0], "ok"
    if not candidates:
        return None, "not_found"
    return None, "ambiguous"


def find_offsite(discover=discover_candidates, wait_seconds=180, interval=15):
    deadline = time.time() + wait_seconds
    while True:
        path, reason = pick_offsite(discover())
        if path or reason == "ambiguous" or time.time() >= deadline:
            return path, reason
        time.sleep(interval)


def check_db(path):
    con = sqlite3.connect(path)
    try:
        result = con.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        con.close()
    if result != "ok":
        raise RuntimeError("quick_check failed: %s" % result)


def prune_prerun(directory, keep=PRERUN_KEEP):
    names = sorted((f for f in os.listdir(directory) if PRERUN_RE.match(f)), reverse=True)
    for old in names[keep:]:
        os.remove(os.path.join(directory, old))
        logger.info("Removed old prerun snapshot: %s", old)


def prerun_snapshot(db_path=DB_PATH, backup_dir=BACKUP_DIR, keep=PRERUN_KEEP):
    """Local snapshot BEFORE any writes. No off-laptop copy, no waiting. Raises on any problem."""
    if not os.path.isfile(db_path) or os.path.getsize(db_path) == 0:
        raise FileNotFoundError("DB missing or empty: %s" % db_path)
    target_dir = os.path.join(backup_dir, PRERUN_DIR_NAME)
    os.makedirs(target_dir, exist_ok=True)
    name = "ozon_prerun_%s.db" % datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(target_dir, name)
    shutil.copy2(db_path, path)
    try:
        check_db(path)
    except Exception:
        os.remove(path)
        raise
    size_mb = os.path.getsize(path) / (1024 * 1024)
    logger.info("PRERUN|OK|%s (%.1f MB), quick_check ok", path, size_mb)
    prune_prerun(target_dir, keep)
    return path


def backup(db_path=DB_PATH, backup_dir=BACKUP_DIR, discover=discover_candidates, wait_seconds=180, keep=KEEP):
    os.makedirs(backup_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = "ozon_%s.db" % timestamp
    backup_path = os.path.join(backup_dir, name)
    shutil.copy2(db_path, backup_path)
    try:
        check_db(backup_path)
    except Exception:
        os.remove(backup_path)
        raise
    size_mb = os.path.getsize(backup_path) / (1024 * 1024)
    logger.info("Backup created: %s (%.1f MB), quick_check ok", backup_path, size_mb)
    prune(backup_dir, keep)

    offsite, reason = find_offsite(discover, wait_seconds)
    if not offsite:
        logger.warning("OFFSITE|SKIP|%s", reason)
        return 3
    try:
        tmp = os.path.join(offsite, name + ".tmp")
        shutil.copy2(backup_path, tmp)
        os.replace(tmp, os.path.join(offsite, name))
        prune(offsite, keep)
    except OSError as exc:
        logger.warning("OFFSITE|FAIL|%s", exc)
        return 3
    logger.info("OFFSITE|OK|%s", os.path.join(offsite, name))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--prerun" in argv:
        try:
            prerun_snapshot()
        except Exception as exc:
            logger.error("PRERUN|FAIL|%s", exc)
            return 1
        return 0
    return backup()


if __name__ == "__main__":
    sys.exit(main())
