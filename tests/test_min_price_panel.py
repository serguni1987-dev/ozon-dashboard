from datetime import datetime, timezone

import pytest

from unitka import min_price_panel as p
from unitka import min_price_timer as t

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
FOUND = {name: {"product_id": pid, "min_price": price} for name, pid, price in [
    ("A", 1, 5.0), ("B", 2, 5.0), ("C", 3, 5.0), ("D", 4, 0.0), ("E", 5, 5.0)]}
STATUSES = {
    1: {"expired_at": "2027-01-17T10:00:00.123456789Z", "min_price_for_auto_actions_enabled": True},
    2: {"expired_at": "2026-12-20T10:00:00Z", "min_price_for_auto_actions_enabled": True},
    3: {"expired_at": "", "min_price_for_auto_actions_enabled": False},
    4: {"expired_at": "2026-12-19T10:00:00Z", "min_price_for_auto_actions_enabled": True},
}
OUT = """2026-12-18 15:00:00 - OVS0011602201: price 13157, old_price 19637, min_price 0 -> 8252 (NOT SENT)
2026-12-18 15:00:00 - SM001200220: skipped, min_price is not below price
2026-12-18 15:00:00 - SM001200221: price 7570, old_price 9000, min_price 5000 -> 5898 (NOT SENT)
"""


def test_timer_classify():
    groups = t.classify(FOUND, STATUSES, 7, NOW)
    assert [e[0] for e in groups["ok"]] == ["A"]
    assert [e[0] for e in groups["renew"]] == ["B"]
    assert [e[0] for e in groups["inactive"]] == ["C", "E"]


def test_timer_apply_needs_confirm_and_sane_window(monkeypatch):
    monkeypatch.setattr(t, "run", lambda *a, **k: pytest.fail("run must not be reached"))
    with pytest.raises(SystemExit):
        t.main(["--apply"])
    with pytest.raises(SystemExit):
        t.main(["--renew-within", "60"])


def test_panel_parse_preview():
    rows, skipped = p.parse_preview(OUT)
    assert [r["offer"] for r in rows] == ["OVS0011602201", "SM001200221"]
    assert rows[0]["new"] == 8252 and rows[1]["old_min"] == 5000 and skipped == 1


def test_panel_apply_passes_expect_and_stops_when_writer_fails(monkeypatch):
    calls = []

    def fake(module, args, cwd, timeout=900):
        calls.append((module, args))
        return (1 if module == p.WRITER else 0), ""

    monkeypatch.setattr(p, "run_module", fake)
    steps = p.apply({"rows": [{"offer": "A"}, {"offer": "B"}]}, ".")
    args = calls[0][1]
    assert len(steps) == 1 and args[args.index("--expect") + 1] == "2"


def test_panel_apply_without_changes_only_renews(monkeypatch):
    calls = []
    monkeypatch.setattr(p, "run_module", lambda m, a, c, timeout=900: calls.append(m) or (0, ""))
    p.apply({"rows": []}, ".")
    assert calls == [p.TIMER]