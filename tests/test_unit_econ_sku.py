from unitka import base_price_apply as a
from unitka import unit_econ_sku as s

P = {"acq": 0, "tax": 0, "ads": 5, "misc": 3, "returns": 2, "logistics_share": 0, "target_margin": 10}
CAT = {"A": {"sku": 1, "cost": 300.0, "stock": 2}}
LIVE = {"A": {"price": 1000.0, "commission": 50.0, "logistics": 200.0, "logistics_min": 100.0}}


def test_margin_at_min_logistics():
    rows, skipped = s.scratch_rows(CAT, LIVE, P)
    r = rows[0]
    assert skipped == [] and r["logistics"] == 100.0
    assert round(r["margin"], 6) == 0.0 and round(r["diff"], 6) == -10.0
    assert round(r["break_even"], 6) == 1000.0
    assert round(r["target_price"], 6) == round(400 / 0.3, 6)


def test_logistics_share():
    assert s.logistics_for(LIVE["A"], 100) == 200.0
    assert s.logistics_for(LIVE["A"], 50) == 150.0
    assert s.logistics_for({"logistics": 200.0}, 0) == 200.0


def test_skips():
    assert s.scratch_rows({"A": {"sku": 1, "cost": 0.0, "stock": 1}}, LIVE, P)[1] == [("A", "нет себестоимости")]
    assert s.scratch_rows(CAT, {}, P)[1] == [("A", "нет цены из Ozon")]
    assert s.scratch_rows(CAT, {"A": {"price": 1000.0, "commission": None, "logistics": 5.0}}, P)[1] \
        == [("A", "Ozon не вернул комиссию")]
    assert s.scratch_rows({"A": {"sku": 1, "cost": 300.0, "stock": 0}}, LIVE, P) == ([], [])


def test_live_card_logistics_min():
    item = {"price": {"price": 1000}, "commissions": {
        "sales_percent_fbo": 50, "fbo_direct_flow_trans_min_amount": 60,
        "fbo_direct_flow_trans_max_amount": 500, "fbo_deliv_to_customer_amount": 25}}
    card = a.live_card(item)
    assert card["logistics"] == 525.0 and card["logistics_min"] == 85.0


def test_fixed_logistics_and_params(tmp_path):
    live = {"A": {"logistics": 200.0, "logistics_min": 100.0}, "B": {"logistics": 0.0}}
    assert s.fixed_logistics(live, 50) == {"A": 150.0}

    class Cfg:
        DB_PATH = str(tmp_path / "pulse.db")

    assert s.load_params(Cfg) is None
    s.params_path(Cfg).write_text('{"ads": 7}', encoding="utf-8")
    got = s.load_params(Cfg)
    assert got["ads"] == 7.0 and got["target_margin"] == 10.0
