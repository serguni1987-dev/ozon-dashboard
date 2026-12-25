import pytest

from unitka import base_price_apply as bpa

PARAMS = {"margin": 10.0, "floor_margin": 5.0, "other_pct": 3.0, "overhead_pct": 15.0,
          "wholesale_pct": 10.0, "ship": 365.0}
LIVE = {"price": 10000.0, "old_price": 16000.0, "min_price": 8000.0, "commission": 52.0,
        "logistics": 535.0, "index": ""}
COSTS = {"A": {"cost": 3365.0, "sku": 1, "since": "2026-01-01"}}
SUP = {"A": {"price": 3000.0, "amount": 5.0}}
WANT = {"offer_id": "A", "price": "19500", "old_price": "31200", "min_price": "15600",
        "min_price_for_auto_actions_enabled": True}
BEFORE = {"A": {"price": 10000.0, "old_price": 16000.0, "min_price": 8000.0}}
AFTER = {"A": {"price": 19500.0, "old_price": 31200.0, "min_price": 15600.0}}


class FakeClient:
    def __init__(self, ok=True):
        self.sent, self.ok = [], ok

    def update_prices(self, items):
        self.sent.append(items)
        return {"result": [{"offer_id": i["offer_id"], "updated": self.ok, "errors": []} for i in items]}


def test_parse_supplier_csv_cp1251_and_headers():
    text = "name : Название;code_1c : 1C;amount : Количество;price : Цена\r\nТовар;A;5;3 000,5\r\nПустой;;1;100\r\n"
    assert bpa.parse_supplier_csv(text.encode("cp1251")) == {"A": {"price": 3000.5, "amount": 5.0}}


def test_parse_supplier_csv_requires_columns():
    with pytest.raises(ValueError):
        bpa.parse_supplier_csv(b"a;b\r\n1;2\r\n")


def test_parse_costs_csv_uses_new_price_only_when_its_date_has_come():
    text = ("offer_id;sku;cost_price;date_from;cost_price_new;date_from_new\n"
            "A;1;3000;2026-01-01;3365;2026-12-19\n"
            "B;2;100;01.01.2026;;\n"
            "C;;50;2026-01-01;;\n"
            "D;4;70;2026-01-01;90;2026-12-25\n")
    got = bpa.parse_costs_csv(text, "2026-12-19")
    assert got["A"] == {"cost": 3365.0, "sku": 1, "since": "2026-12-19"}
    assert got["B"] == {"cost": 100.0, "sku": 2, "since": "2026-01-01"}
    assert got["C"]["sku"] is None and got["D"]["cost"] == 70.0


def test_parse_costs_csv_requires_columns():
    with pytest.raises(ValueError):
        bpa.parse_costs_csv("offer_id;cost_price\nA;1\n", "2026-12-19")


def test_stale_costs_detects_file_not_loaded_into_db():
    assert bpa.stale_costs(COSTS, {1: 3000.0}) == ["A"]
    assert bpa.stale_costs(COSTS, {1: 3365.0}) == []


def test_price_for_matches_margin():
    assert bpa.price_for(1365.0, 535.0, 70.0, 10.0) == 9500.0
    assert bpa.price_for(0.0, 535.0, 70.0, 10.0) is None
    assert bpa.price_for(1365.0, 535.0, 95.0, 10.0) is None


def test_plan_item_computes_price_old_price_and_limit():
    row = bpa.plan_item("A", LIVE, COSTS, PARAMS, SUP)
    assert row["action"] == bpa.UPDATE and row["item"] == WANT
    assert row["margin_now"] == -9.0 and row["margin_new"] == 10.0 and row["margin_wholesale"] == 13.4
    assert row["supplier_retail"] == 3365.0 and row["supplier_diff"] == 0.0 and row["stock"] == 5.0


def test_plan_item_skips_unsafe_rows():
    assert bpa.plan_item("B", LIVE, COSTS, PARAMS)["action"] == bpa.SKIP
    assert bpa.plan_item("A", {**LIVE, "commission": None}, COSTS, PARAMS)["action"] == bpa.SKIP
    assert bpa.plan_item("A", {**LIVE, "logistics": 0.0}, COSTS, PARAMS)["action"] == bpa.SKIP
    assert bpa.plan_item("A", {**LIVE, "price": 0.0}, COSTS, PARAMS)["action"] == bpa.SKIP
    assert bpa.plan_item("A", {**LIVE, "price": 3000.0}, COSTS, PARAMS)["action"] == bpa.SKIP


def test_plan_item_keep_when_already_set():
    live = {**LIVE, "price": 19500.0, "old_price": 31200.0, "min_price": 15600.0}
    row = bpa.plan_item("A", live, COSTS, PARAMS)
    assert row["action"] == bpa.KEEP and row["item"] is None


def test_price_follows_cost_from_costs_file():
    wholesale = {"A": {"cost": 2700.0, "sku": 1, "since": "2026-12-19"}}
    assert bpa.plan_item("A", LIVE, wholesale, PARAMS)["new_price"] == 16175.0


def test_build_plan_only_stock_and_order():
    live = {"A": LIVE, "C": LIVE}
    costs = {"A": COSTS["A"], "C": COSTS["A"]}
    sup = {"A": {"price": 3000.0, "amount": 0.0}, "C": {"price": 3000.0, "amount": 2.0}}
    assert [r["offer_id"] for r in bpa.build_plan(live, costs, PARAMS, sup, only_stock=True)] == ["C"]
    assert [r["offer_id"] for r in bpa.build_plan(live, costs, PARAMS)] == ["A", "C"]


def test_write_prices_sends_and_verifies(tmp_path):
    calls = []

    def reader(client, offers):
        calls.append(offers)
        return BEFORE if len(calls) == 1 else AFTER

    client = FakeClient()
    res = bpa.write_prices(client, [WANT], BEFORE, tmp_path, reader=reader, pause=0)
    assert res["sent"] == 1 and not res["failed"] and not res["problems"] and not res["aborted"]
    assert client.sent == [[WANT]] and len(list(tmp_path.glob("base_price_apply_*.json"))) == 1


def test_write_prices_aborts_when_ozon_changed(tmp_path):
    changed = {"A": {"price": 12000.0, "old_price": 16000.0, "min_price": 8000.0}}
    client = FakeClient()
    res = bpa.write_prices(client, [WANT], BEFORE, tmp_path, reader=lambda c, o: changed, pause=0)
    assert res["aborted"] == ["A"] and client.sent == []


def test_write_prices_reports_rejected_and_mismatch(tmp_path):
    client = FakeClient(ok=False)
    res = bpa.write_prices(client, [WANT], BEFORE, tmp_path, reader=lambda c, o: BEFORE, pause=0)
    assert len(res["failed"]) == 1 and res["problems"] == ["A"]