# -*- coding: utf-8 -*-
from unitka import organize_sheets as o

TITLES = [t for g in o.GROUPS for t in g[4]]


def fake(extra=()):
    names = list(reversed(TITLES)) + list(extra)
    return [{"sheetId": 100 + i, "title": n, "index": i, "hidden": i % 2 == 0} for i, n in enumerate(names)]


def test_all_39_sheets_are_mapped_once():
    assert len(TITLES) == 39 and len(set(TITLES)) == 39
    plan = o.build_plan(fake())
    assert [p["new_index"] for p in plan] == list(range(39))
    assert all(p["code"] != "?" for p in plan)


def test_order_and_visibility():
    plan = o.build_plan(fake())
    assert [p["title"] for p in plan][:3] == ["План действий", "ПУЛЬТ", "🚀 ДАШБОРД"]
    archive = [p for p in plan if p["code"] == "F"]
    assert len(archive) == 8 and all(p["new_hidden"] for p in archive)
    assert not any(p["new_hidden"] for p in plan if p["code"] != "F")


def test_unknown_sheet_goes_last_and_keeps_state():
    sheets = fake(["Мой новый лист"])
    sheets[-1]["hidden"] = True
    plan = o.build_plan(sheets)
    assert plan[-1]["title"] == "Мой новый лист" and plan[-1]["new_hidden"] is True and plan[-1]["color"] is None
    assert "tabColorStyle" not in o.build_requests(plan)[-1]["updateSheetProperties"]["properties"]


def test_matching_ignores_case_and_spaces():
    sheets = [{"sheetId": 1, "title": "  пульт ", "index": 0, "hidden": False}]
    assert o.build_plan(sheets)[0]["group"] == "Каждый день"


def test_requests_do_not_rename_or_delete():
    reqs = o.build_requests(o.build_plan(fake()))
    assert all(set(r) == {"updateSheetProperties"} for r in reqs)
    assert all("title" not in r["updateSheetProperties"]["properties"] for r in reqs)


def test_restore_roundtrip_keeps_order_and_color():
    sheets = fake()
    sheets[3]["tabColorStyle"] = {"rgbColor": {"red": 1}}
    saved = o.snapshot(sheets)
    reqs = o.restore_requests(saved)
    assert [r["updateSheetProperties"]["properties"]["index"] for r in reqs] == list(range(39))
    assert reqs[3]["updateSheetProperties"]["properties"]["tabColorStyle"] == {"rgbColor": {"red": 1}}
