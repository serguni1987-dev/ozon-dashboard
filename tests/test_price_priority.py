import pytest

from unitka import rules as r


def make_data(**overrides):
    data = {"sku": "priority-test-sku", "offer_id": "priority-test-offer",
            "price": 100.0, "min_price": 120.0, "stock": 2}
    data.update(overrides)
    return data


@pytest.mark.parametrize("sold, expected", [
    (0, 2), (0.0, 2), (1, 1), (3, 1), (None, 1), ("", 1), ("bad", 1),
    (float("nan"), 1), (float("inf"), 1), (-1, 1)])
def test_price_priority_depends_on_known_sales(sold, expected):
    task = r.check_price_below_min(make_data(sold_14d=sold))
    assert task is not None
    assert task.severity == expected


def test_missing_sales_do_not_lower_priority():
    assert r.check_price_below_min(make_data()).severity == 1


def test_sales_only_change_priority_not_identity_or_estimate():
    idle = r.check_price_below_min(make_data(sold_14d=0))
    active = r.check_price_below_min(make_data(sold_14d=1))
    assert (idle.severity, active.severity) == (2, 1)
    for field in ("rule_id", "sku", "offer_id", "problem", "action", "money_impact"):
        assert getattr(idle, field) == getattr(active, field)
    assert idle.money_impact == pytest.approx(40.0)


@pytest.mark.parametrize("stock", [0, -1])
def test_no_task_without_stock(stock):
    assert r.check_price_below_min(make_data(stock=stock, sold_14d=0)) is None
