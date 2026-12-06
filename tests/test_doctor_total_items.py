"""Doctor: Ozon prices response uses total_items, falls back to legacy total."""
import pytest

from unitka import doctor


@pytest.mark.parametrize("data,expected", [
    ({"total_items": 5}, 5),
    ({"total": 7}, 7),
    ({"total_items": 5, "total": 7}, 5),
    ({"total_items": 0, "total": 7}, 0),
    ({}, "?"),
    ({"total_items": None, "total": None}, "?"),
])
def test_declared_total(data, expected):
    assert doctor._declared_total(data) == expected


def test_check_ozon_reports_total_items(monkeypatch):
    class FakeClient:
        def _post(self, path, body):
            assert path == "/v5/product/info/prices"
            return {"items": [], "total_items": 42}

    messages, failures = [], []
    monkeypatch.setattr(doctor.config, "OZON_CLIENT_ID", "id", raising=False)
    monkeypatch.setattr(doctor.config, "OZON_API_KEY", "key", raising=False)
    monkeypatch.setattr("unitka.ozon_client.OzonClient", FakeClient)
    monkeypatch.setattr(doctor, "ok", messages.append)
    monkeypatch.setattr(doctor, "fail", failures.append)
    doctor.check_ozon()
    assert failures == []
    assert "42" in messages[0]
