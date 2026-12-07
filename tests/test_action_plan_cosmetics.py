import inspect

from unitka import calc_action_plan as ap


def test_legend_row_height_is_compact():
    reqs = ap.data_format_requests(9, 200, [1])
    heights = [x["updateDimensionProperties"] for x in reqs
               if "updateDimensionProperties" in x
               and x["updateDimensionProperties"]["range"]["dimension"] == "ROWS"]
    assert [(h["range"]["startIndex"], h["properties"]["pixelSize"]) for h in heights] == [(2, 30)]


def test_title_fill_spans_all_columns():
    src = inspect.getsource(ap.main)
    assert '"startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": N_COLS' in src
