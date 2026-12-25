import json

import pytest

from unitka import actions_apply as aa
from unitka import actions_panel
from unitka.ozon_client import OzonError


class Fake:
    def __init__(self, handlers):
        self.handlers, self.calls = handlers, []

    def _post(self, path, payload):
        self.calls.append((path, payload))
        handler = self.handlers[path]
        result = handler(payload) if callable(handler) else handler
        if isinstance(result, Exception):
            raise result
        return result


def prod(pid, price=36306, action=9699, limit=28834, **extra):
    base = {"id": pid, "price": {"amount": str(price), "currency": "RUB"},
            "action_price": {"amount": str(action), "currency": "RUB"},
            "max_action_price": {"amount": str(action), "currency": "RUB"},
            "min_seller_price": {"amount": str(limit), "currency": "RUB"}, "add_mode": "AUTO", "min_stock": 1}
    base.update(extra)
    return base


def test_money_reads_amount_objects_and_garbage():
    assert aa.money({"amount": "9 699,5", "currency": "RUB"}) == 9699.5
    assert aa.money(12) == 12.0
    assert aa.money(None) == 0.0 and aa.money("x") == 0.0 and aa.money(float("nan")) == 0.0


def test_list_actions_keeps_participating_and_rejects_bad_shape():
    data = {"result": [{"id": 1, "is_participating": True}, {"id": 2, "is_participating": False}, {"id": 3}]}
    assert [a["id"] for a in aa.list_actions(None, lambda c, p: data)] == [1, 3]
    with pytest.raises(OzonError):
        aa.list_actions(None, lambda c, p: {"result": "x"})


def test_products_of_follows_cursor_and_detects_loop():
    pages = [{"products": [prod(i) for i in range(100)], "last_id": "a"}, {"products": [prod(100 + i) for i in range(50)], "last_id": "b"}]
    client = Fake({"/v2/actions/products": lambda payload: pages.pop(0)})
    assert len(aa.products_of(client, 7)) == 150
    assert client.calls[1][1]["last_id"] == "a" and client.calls[0][1]["action_id"] == 7
    loop = Fake({"/v2/actions/products": {"products": [prod(i) for i in range(100)], "last_id": "same"}})
    with pytest.raises(OzonError):
        aa.products_of(loop, 7)
    with pytest.raises(OzonError):
        aa.products_of(Fake({"/v2/actions/products": {"products": "x"}}), 7)


def test_build_rows_estimates_profit_and_flags_below_limit():
    action = {"id": 4596044, "title": "Распродажа стока", "action_type": "STOCK_SALE", "auto_add_dates": ["2027-01-01T00:00:00Z"]}
    econ = {"OCP00224": {"cost": 6284.0, "fixed": 529.01, "rates": 70.7}}
    rows = aa.build_rows([(action, prod(725406360))], {725406360: "OCP00224"}, econ, {"OCP00224": 0})
    row = rows[0]
    assert row["profit"] == -3971.0 and row["loss"] and row["below_limit"] and row["discount_pct"] == 73.3
    assert row["ozon_stock"] == 0 and row["auto_add_dates"] == ["2027-01-01T00:00:00Z"]
    no_econ = aa.build_rows([(action, prod(1, action=30000))], {1: "X"}, {}, None)[0]
    assert no_econ["profit"] is None and not no_econ["below_limit"] and no_econ["ozon_stock"] is None


def test_pick_scopes_and_count():
    rows = [{"action_id": 1, "below_limit": True, "loss": False, "ozon_stock": 0, "discount_pct": 70.0},
            {"action_id": 1, "below_limit": False, "loss": False, "ozon_stock": 2, "discount_pct": 5.0},
            {"action_id": 2, "below_limit": False, "loss": True, "ozon_stock": 1, "discount_pct": 20.0},
            {"action_id": 2, "below_limit": True, "loss": True, "ozon_stock": 1, "discount_pct": 0.0}]
    assert len(aa.pick(rows)) == 2
    assert aa.pick(rows, scope=aa.SCOPE_ALL) == []
    assert len(aa.pick(rows, [1], aa.SCOPE_ALL)) == 2
    assert aa.pick(rows, only_stock=True) == [rows[2]]
    assert aa.pick(rows, count=1) == [rows[0]]


def row(pid, aid=10, mode="SELLER", dates=None, base=36306, mx=9699):
    return {"action_id": aid, "product_id": pid, "offer_id": f"O{pid}", "add_mode": mode, "auto_add_dates": dates or [],
            "base_price": base, "max_action_price": mx, "min_stock": 1}


def test_remove_uses_deactivate_then_update_and_verifies(tmp_path):
    client = Fake({
        "/v2/actions/products/deactivate": {"result": {"product_ids": [1], "rejected": [{"product_id": 2, "reason": "x"}]}},
        "/v1/actions/products/update": {"deactivated_product_ids": ["2"], "active_product_ids": [], "rejected": []},
    })
    result = aa.remove_products(client, [row(1), row(2)], tmp_path, reader=lambda c, g: {10: set()}, pause=0)
    assert [c[0] for c in client.calls] == ["/v2/actions/products/deactivate", "/v1/actions/products/update"]
    update = client.calls[1][1]
    assert update["products"] == [{"product_id": 2, "action_price": {"amount": "36306", "currency": "RUB"}, "stock": 1}]
    assert len(result["removed"]) == 2 and not result["still_in"] and result["verified"]
    saved = json.loads(open(result["journal"], encoding="utf-8").read())
    assert saved["before"][0]["offer_id"] == "O1" and saved["verified"] is True


def test_update_price_is_above_action_maximum_even_if_base_is_lower(tmp_path):
    client = Fake({"/v2/actions/products/deactivate": {"result": {"product_ids": []}},
                   "/v1/actions/products/update": {"deactivated_product_ids": []}})
    aa.remove_products(client, [row(1, base=5000, mx=9699)], tmp_path, reader=lambda c, g: {10: {1}}, pause=0)
    assert client.calls[1][1]["products"][0]["action_price"]["amount"] == "9700"


def test_auto_add_removal_only_for_auto_products_with_dates(tmp_path):
    client = Fake({"/v2/actions/products/deactivate": {"result": {"product_ids": []}},
                   "/v1/actions/products/update": {"deactivated_product_ids": []},
                   "/v2/actions/auto-add/products/delete": {"product_ids": ["1"]}})
    rows = [row(1, mode="AUTO", dates=["2027-01-01T00:00:00Z"]), row(2, mode="SELLER")]
    result = aa.remove_products(client, rows, tmp_path, reader=lambda c, g: {10: {1, 2}}, pause=0)
    last = client.calls[-1]
    assert last[0] == "/v2/actions/auto-add/products/delete"
    assert last[1] == {"action_id": 10, "auto_add_date": "2027-01-01T00:00:00Z", "product_ids": [1]}
    assert len(result["still_in"]) == 2 and not result["removed"]


def test_ozon_error_is_reported_not_raised_and_journal_written_first(tmp_path):
    client = Fake({"/v2/actions/products/deactivate": OzonError("HTTP 403"),
                   "/v1/actions/products/update": OzonError("HTTP 403")})
    result = aa.remove_products(client, [row(1)], tmp_path, reader=lambda c, g: {10: {1}}, pause=0)
    assert len(result["errors"]) == 2 and len(result["still_in"]) == 1


def test_unverified_when_reread_fails(tmp_path):
    client = Fake({"/v2/actions/products/deactivate": {"result": {"product_ids": [1]}}})

    def boom(c, g):
        raise OzonError("down")
    result = aa.remove_products(client, [row(1)], tmp_path, reader=boom, pause=0)
    assert result["verified"] is False and result["removed"] == [] and result["errors"]


def test_offers_and_stocks_readers():
    client = Fake({"/v5/product/info/prices": {"items": [{"product_id": 5, "offer_id": "A"}], "cursor": ""},
                   "/v4/product/info/stocks": {"items": [{"offer_id": "A", "stocks": [{"type": "fbo", "present": 2},
                                                                                       {"type": "fbs", "present": 1}]}], "cursor": ""}})
    assert aa.offers_by_pid(client, [5]) == {5: "A"}
    assert aa.ozon_stocks(client, ["A", ""]) == {"A": 3}


def test_econ_from_data_adds_overhead_and_skips_incomplete():
    data = {"overhead": 15.33, "items": {
        "A": {"eco": {"cost_unit": 6284.0}, "rec": {"rates_pct": 55.37, "fixed_unit": 529.01}},
        "B": {"eco": {"cost_unit": 0.0}, "rec": {"rates_pct": 50.0}},
        "C": {"eco": {"cost_unit": 10.0}, "rec": {"rates_pct": None}}}}
    econ = actions_panel.econ_from_data(data)
    assert list(econ) == ["A"] and round(econ["A"]["rates"], 2) == 70.7 and econ["A"]["fixed"] == 529.01
    assert actions_panel.econ_from_data(None) == {}
