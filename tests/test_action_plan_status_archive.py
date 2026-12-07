from datetime import date, timedelta

from unitka import calc_action_plan as ap

WORK = "🔧 В работе"
DAY0 = date(2026, 12, 8)


def test_status_on_sheet_is_kept_and_archived():
    resolved, arch = ap.resolve_statuses({"k": WORK}, {}, {"k"}, DAY0)
    assert resolved == {"k": WORK}
    assert arch == {"k": (WORK, DAY0.isoformat())}


def test_vanished_task_status_is_restored_within_keep_days():
    _, arch = ap.resolve_statuses({"k": WORK}, {}, set(), DAY0)
    back = DAY0 + timedelta(days=ap.STATUS_KEEP_DAYS)
    resolved, _ = ap.resolve_statuses({}, arch, {"k"}, back)
    assert resolved == {"k": WORK}


def test_status_expires_after_keep_days():
    _, arch = ap.resolve_statuses({"k": WORK}, {}, set(), DAY0)
    late = DAY0 + timedelta(days=ap.STATUS_KEEP_DAYS + 1)
    resolved, arch2 = ap.resolve_statuses({}, arch, {"k"}, late)
    assert resolved == {}
    assert arch2 == {}


def test_manual_reset_to_new_beats_archive():
    arch = {"k": (WORK, DAY0.isoformat())}
    resolved, arch2 = ap.resolve_statuses({"k": ap.STATUS_NEW}, arch, {"k"}, DAY0)
    assert resolved == {"k": ap.STATUS_NEW}
    assert "k" not in arch2


def test_sheet_status_beats_archive():
    arch = {"k": ("✅ Готово", DAY0.isoformat())}
    resolved, arch2 = ap.resolve_statuses({"k": WORK}, arch, {"k"}, DAY0)
    assert resolved == {"k": WORK}
    assert arch2["k"][0] == WORK


def test_empty_status_means_new_and_is_not_archived():
    resolved, arch = ap.resolve_statuses({"k": ""}, {}, {"k"}, DAY0)
    assert resolved == {"k": ap.STATUS_NEW}
    assert arch == {}


def test_broken_archive_date_is_dropped():
    resolved, arch = ap.resolve_statuses({}, {"k": (WORK, "не дата")}, {"k"}, DAY0)
    assert resolved == {} and arch == {}


def test_unknown_task_without_history_gets_no_status():
    resolved, _ = ap.resolve_statuses({}, {}, {"k"}, DAY0)
    assert resolved == {}
