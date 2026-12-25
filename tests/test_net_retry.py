import pytest
from unitka.net_retry import install, with_retry


def test_install_is_idempotent():
    import gspread
    install()
    first = gspread.Client.open_by_key
    install()
    assert gspread.Client.open_by_key is first
    assert first._retry_wrapped


def test_retry_then_success():
    calls = []
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionResetError(10054, "reset")
        return "ok"
    assert with_retry(flaky, tries=4, pause=0)() == "ok"


def test_gives_up():
    def broken():
        raise ConnectionResetError(10054, "reset")
    with pytest.raises(ConnectionResetError):
        with_retry(broken, tries=2, pause=0)()
