from unitka import update_min_prices as ump


def test_floor_plan_splits_settable_and_blocked():
    floors = {1: {"floor": 7439.04}, 2: {"floor": 9000.0}, 3: {"floor": None}, 4: {"floor": 5000.0}}
    mapping = {1: "A", 2: "B", 3: "C", 4: "D"}
    prices = {"A": 7670.0, "B": 8000.0, "C": 100.0}
    tasks, blocked = ump.build_floor_plan(floors, mapping, prices)
    assert tasks == [{"offer_id": "A", "min_price": 7440.0, "current_price": 7670.0}]
    assert blocked == [{"offer_id": "B", "min_price": 9000.0, "current_price": 8000.0}]


def test_floor_plan_skips_ambiguous_offer_mapping():
    floors = {5: {"floor": 100.0}, 6: {"floor": 100.0}}
    tasks, blocked = ump.build_floor_plan(floors, {5: "E", 6: "E"}, {"E": 500.0})
    assert tasks == [] and blocked == []
