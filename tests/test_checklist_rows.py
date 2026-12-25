from unitka import build_checklist as bc


def test_daily_has_new_signals():
    texts = " ".join(r[2] for r in bc.DAILY)
    assert "Цена не покрывает общие расходы" in texts
    assert "по вине продавца" in texts


def test_all_steps_have_five_fields():
    for _, items in bc.SECTIONS:
        for row in items:
            assert len(row) == 5 and all(row)


def test_rows_have_checkbox_column():
    rows, _, steps = bc.checklist_rows({})
    assert all(len(rows[i]) == bc.N_COLS and rows[i][5] is False for i in steps)
