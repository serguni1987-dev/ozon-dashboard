import pytest

from unitka import min_price_writer as w

PLAN = [{"offer_id": o, "min_price": m, "current_price": p} for o, m, p in [
    ("RAISE", 8252.0, 13157.0), ("SAME", 7445.0, 10168.0), ("EQ", 7760.0, 8656.0),
    ("UNSET", 5000.0, 9000.0), ("LOWER", 6000.0, 9000.0)]]
CARDS = {
    "RAISE": {"price": 13157.0, "old_price": 0.0, "min_price": 8054.0},
    "SAME": {"price": 10168.0, "old_price": 0.0, "min_price": 7445.0},
    "EQ": {"price": 8656.0, "old_price": 0.0, "min_price": 8656.0},
    "UNSET": {"price": 9000.0, "old_price": 0.0, "min_price": 0.0},
    "LOWER": {"price": 9000.0, "old_price": 0.0, "min_price": 7000.0},
}


def test_scope_raise_only_increases():
    assert w.select_offers(PLAN, CARDS, "raise") == ["RAISE"]


def test_scope_all_skips_unchanged():
    assert w.select_offers(PLAN, CARDS, "all") == ["RAISE", "EQ", "UNSET", "LOWER"]


def test_scope_arguments_are_guarded(monkeypatch):
    monkeypatch.setattr(w, "run", lambda *a, **k: pytest.fail("run must not be reached"))
    with pytest.raises(SystemExit):
        w.main(["--scope", "raise", "--apply", "--confirm", w.CONFIRM_PHRASE])
    with pytest.raises(SystemExit):
        w.main(["--scope", "raise", "--offers", "A"])