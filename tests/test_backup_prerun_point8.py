"""Point 8: pre-run snapshot before daily_update writes."""
import os
import sqlite3
from pathlib import Path

import pytest

from unitka import backup_db

ROOT = Path(__file__).resolve().parents[1]


def make_db(path, rows=3):
    con = sqlite3.connect(path)
    con.execute("create table t(x integer)")
    con.executemany("insert into t values (?)", [(i,) for i in range(rows)])
    con.commit()
    con.close()


def test_prerun_creates_checked_copy_in_own_folder(tmp_path):
    db = tmp_path / "ozon.db"
    make_db(db)
    bdir = tmp_path / "_backups"
    path = backup_db.prerun_snapshot(str(db), str(bdir))
    assert os.path.dirname(path) == str(bdir / "prerun")
    assert backup_db.PRERUN_RE.match(os.path.basename(path))
    con = sqlite3.connect(path)
    assert con.execute("select count(*) from t").fetchone()[0] == 3
    con.close()
    assert [p.name for p in bdir.iterdir()] == ["prerun"]


def test_prerun_rejects_missing_or_empty_db(tmp_path):
    bdir = tmp_path / "_backups"
    with pytest.raises(FileNotFoundError):
        backup_db.prerun_snapshot(str(tmp_path / "nope.db"), str(bdir))
    empty = tmp_path / "ozon.db"
    empty.write_bytes(b"")
    with pytest.raises(FileNotFoundError):
        backup_db.prerun_snapshot(str(empty), str(bdir))


def test_prerun_removes_corrupt_copy(tmp_path):
    bad = tmp_path / "ozon.db"
    bad.write_bytes(b"this is not a sqlite database" * 100)
    bdir = tmp_path / "_backups"
    with pytest.raises(Exception):
        backup_db.prerun_snapshot(str(bad), str(bdir))
    assert list((bdir / "prerun").iterdir()) == []


def test_prune_prerun_keeps_newest_and_ignores_foreign_files(tmp_path):
    for d in range(1, 8):
        (tmp_path / ("ozon_prerun_2026010%d_000000.db" % d)).write_bytes(b"x")
    (tmp_path / "ozon_before_manual.db").write_bytes(b"x")
    (tmp_path / "note.txt").write_bytes(b"x")
    backup_db.prune_prerun(str(tmp_path), keep=5)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert [n for n in names if n.startswith("ozon_prerun_")] == [
        "ozon_prerun_2026010%d_000000.db" % d for d in range(3, 8)
    ]
    assert "ozon_before_manual.db" in names and "note.txt" in names


def test_regular_prune_does_not_touch_prerun_folder(tmp_path):
    (tmp_path / "prerun").mkdir()
    (tmp_path / "prerun" / "ozon_prerun_20260101_000000.db").write_bytes(b"x")
    for d in range(1, 10):
        (tmp_path / ("ozon_2026010%d_000000.db" % d)).write_bytes(b"x")
    backup_db.prune(str(tmp_path), keep=7)
    regular = [p.name for p in tmp_path.iterdir() if backup_db.NAME_RE.match(p.name)]
    assert len(regular) == 7
    assert (tmp_path / "prerun" / "ozon_prerun_20260101_000000.db").exists()


def test_main_prerun_exit_codes(monkeypatch):
    monkeypatch.setattr(backup_db, "prerun_snapshot", lambda: "ok")
    assert backup_db.main(["--prerun"]) == 0

    def boom():
        raise RuntimeError("disk full")

    monkeypatch.setattr(backup_db, "prerun_snapshot", boom)
    assert backup_db.main(["--prerun"]) == 1


def test_main_without_flag_runs_regular_backup(monkeypatch):
    monkeypatch.setattr(backup_db, "backup", lambda: 3)
    monkeypatch.setattr(backup_db, "prerun_snapshot", lambda: pytest.fail("must not run"))
    assert backup_db.main([]) == 3


def test_daily_update_takes_snapshot_first_and_stops_on_failure():
    text = (ROOT / "app" / "daily_update.ps1").read_text(encoding="utf-8-sig")
    i_lock = text.index("$PID | Set-Content")
    i_start = text.index("СТАРТ ОБНОВЛЕНИЯ")
    i_pre = text.index('"--prerun"')
    i_regular = text.index('Invoke-PyRetry "unitka.backup_db" -MaxAttempts 1')
    assert i_lock < i_start < i_pre < i_regular
    assert "throw" in text[i_pre:i_pre + 300]
