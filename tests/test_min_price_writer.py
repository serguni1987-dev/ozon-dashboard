import pytest

from unitka import min_price_writer as w

PLAN = [{"offer_id": "A", "min_price": 7440.0, "current_price": 7670.0}]


def test_apply_items_payload():
    cards = {"A": {"price": 7670.0, "old_price": 10000.0, "min_price": 0.0}}
    items, skipped = w.build_apply_items(PLAN, cards, ["A"])
    assert items == [{"offer_id": "A", "price": "7670", "old_price": "10000",
                      "min_price": "7440", "min_price_for_auto_actions_enabled": True}]
    assert skipped == []


def test_apply_items_skips_unsafe_rows():
    plan = [{"offer_id": "A", "min_price": 7670.0, "current_price": 7670.0},
            {"offer_id": "B", "min_price": 3000.0, "current_price": 7000.0},
            {"offer_id": "C", "min_price": 100.0, "current_price": 7000.5}]
    cards = {"A": {"price": 7670.0, "old_price": 0.0, "min_price": 0.0},
             "B": {"price": 7000.0, "old_price": 0.0, "min_price": 0.0},
             "C": {"price": 7000.5, "old_price": 0.0, "min_price": 0.0}}
    items, skipped = w.build_apply_items(plan, cards, ["A", "B", "C", "Z"])
    assert items == []
    assert [offer for offer, _ in skipped] == ["A", "B", "C", "Z"]


def test_writer_blocked_before_any_network(monkeypatch):
    monkeypatch.setattr(w, "run", lambda *a, **k: pytest.fail("run must not be reached"))
    for argv in ([], ["--offers", "A", "--apply"], ["--offers", "1,2,3,4,5,6"],
                 ["--offers", "", "--apply", "--confirm", w.CONFIRM_PHRASE]):
        with pytest.raises(SystemExit):
            w.main(argv)


def test_dry_run_is_default(monkeypatch):
    calls = []
    monkeypatch.setattr(w, "run", lambda offers, send, scope=None, expect=None, **_: calls.append((offers, send)) or 0)
    assert w.main(["--offers", "A,B"]) == 0
    assert calls == [(["A", "B"], False)]