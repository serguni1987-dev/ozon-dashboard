import pytest
from unitka.gsheets import _with_retry


def test_retry_then_success():
    calls = []
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionResetError(10054, "reset")
        return "ok"
    assert _with_retry(flaky, tries=4, pause=0)() == "ok"
    assert len(calls) == 3


def test_retry_gives_up():
    def broken():
        raise ConnectionResetError(10054, "reset")
    with pytest.raises(ConnectionResetError):
        _with_retry(broken, tries=2, pause=0)()
