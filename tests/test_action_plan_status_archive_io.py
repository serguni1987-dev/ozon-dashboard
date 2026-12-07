import gspread

from unitka import calc_action_plan as ap


class FakeWs:
    def __init__(self, values=None, row_count=100, fail_update=False):
        self.values = values or []
        self.row_count = row_count
        self.fail_update = fail_update
        self.written = None
        self.hidden = False
        self.cleared = False
        self.resized = None

    def get_all_values(self):
        return self.values

    def clear(self):
        self.cleared = True

    def update(self, values, range_name, value_input_option=None):
        if self.fail_update:
            raise RuntimeError("boom")
        self.written = (values, range_name, value_input_option)

    def resize(self, rows):
        self.resized = rows

    def hide(self):
        self.hidden = True


class FakeSheet:
    def __init__(self, ws=None):
        self.ws = ws
        self.created = None

    def worksheet(self, title):
        if self.ws is None or title != ap.ARCHIVE_TITLE:
            raise gspread.WorksheetNotFound(title)
        return self.ws

    def add_worksheet(self, title, rows, cols):
        self.created = (title, rows, cols)
        self.ws = FakeWs(row_count=rows)
        return self.ws


def test_load_without_archive_sheet_is_empty():
    assert ap.load_status_archive(FakeSheet()) == {}


def test_load_reads_rows_and_skips_broken_ones():
    ws = FakeWs([["key", "status", "last_seen"], ["a_1", "🔧 В работе", "2026-12-08"], ["bad"], ["", "x", "y"]])
    assert ap.load_status_archive(FakeSheet(ws)) == {"a_1": ("🔧 В работе", "2026-12-08")}


def test_save_creates_sheet_writes_raw_and_hides():
    sh = FakeSheet()
    ap.save_status_archive(sh, {"b_2": ("✅ Готово", "2026-12-07"), "a_1": ("🔧 В работе", "2026-12-08")})
    assert sh.created[0] == ap.ARCHIVE_TITLE
    values, rng, mode = sh.ws.written
    assert values[0] == ["key", "status", "last_seen"]
    assert [r[0] for r in values[1:]] == ["a_1", "b_2"]
    assert (rng, mode) == ("A1", "RAW")
    assert sh.ws.cleared and sh.ws.hidden


def test_save_resizes_small_sheet():
    ws = FakeWs(row_count=2)
    ap.save_status_archive(FakeSheet(ws), {"a_1": ("x", "2026-12-08"), "b_2": ("y", "2026-12-08")})
    assert ws.resized is not None and ws.resized >= 3


def test_save_errors_do_not_break_plan_build():
    ws = FakeWs(fail_update=True)
    ap.save_status_archive(FakeSheet(ws), {"a_1": ("x", "2026-12-08")})
