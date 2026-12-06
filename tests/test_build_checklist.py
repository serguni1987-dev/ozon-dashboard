# -*- coding: utf-8 -*-
from datetime import datetime

from unitka import build_checklist as b
from unitka import freshness, organize_sheets

KNOWN = {t for g in organize_sheets.GROUPS for t in g[4]} | {b.TITLE}


def item(name="Цены", status=freshness.OK, pf="", pt="06.12.2026 19:52"):
    return {"name": name, "table": "t", "mode": "авто", "rows": 1, "period_from": pf, "period_to": pt,
            "loaded_at": "06.12.2026 19:52", "age": "3 ч назад", "status": status, "note": ""}


def test_every_checklist_sheet_exists_in_layout():
    for _, items in b.SECTIONS:
        for when, sheet, todo, ok, bad in items:
            assert sheet in KNOWN, sheet
            assert todo and ok


def test_rows_have_fixed_width_and_checkboxes():
    rows, sections, steps = b.checklist_rows({"ПУЛЬТ": 5})
    assert all(len(r) == b.N_COLS for r in rows)
    assert all(rows[i][5] is False for i in steps)
    assert len(sections) == 3 and len(steps) == sum(len(x[1]) for x in b.SECTIONS)


def test_hyperlink_only_for_known_ids():
    rows, _, steps = b.checklist_rows({"ПУЛЬТ": 5})
    links = [rows[i][1] for i in steps if rows[i][1].startswith("=HYPERLINK")]
    assert links == ['=HYPERLINK("#gid=5","ПУЛЬТ")']
    assert all(rows[i][1] != "" for i in steps)


def test_top_block_has_header_at_row_6_and_all_sources():
    items = [item("Цены"), item("Остатки", freshness.OLD)]
    top = b.top_block(items, datetime(2026, 12, 7, 9, 0), "06.12.2026 20:00")
    assert top[b.FRESH_FIRST_ROW - 1][0] == "Источник"
    assert top[b.FRESH_FIRST_ROW][1] == freshness.STATUS_TEXT[freshness.OK]
    assert top[b.FRESH_FIRST_ROW + 1][1] == freshness.STATUS_TEXT[freshness.OLD]
    assert "07.12.2026 09:00" in top[1][0]


def test_format_requests_put_checkboxes_only_on_step_rows():
    rows, sections, steps = b.checklist_rows({})
    reqs = b.format_requests(7, 10, sections, steps, 11)
    validation = [r for r in reqs if "setDataValidation" in r][0]["setDataValidation"]
    assert validation["range"]["startColumnIndex"] == 5 and validation["rule"]["condition"]["type"] == "BOOLEAN"
    assert not any("deleteSheet" in r for r in reqs)
