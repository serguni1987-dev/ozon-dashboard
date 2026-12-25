import pytest

from unitka import secondary_ingestion as si
from unitka.ingestion_safety import IngestionError

BASE = {"return_id": 1, "logistic": {"return_date": "2026-12-20"}, "posting_number": "P",
        "product": {"sku": 123, "offer_id": "A", "quantity": 1}}


def make(price):
    item = dict(BASE)
    item["product"] = {**BASE["product"], "price": price}
    return item


def test_price_object_with_currency():
    assert si.parse_return(make({"currency_code": "RUB", "price": 6493}))["price"] == 6493.0


def test_price_object_with_amount():
    assert si.parse_return(make({"amount": 100}))["price"] == 100.0


def test_unknown_price_object_rejected():
    with pytest.raises(IngestionError):
        si.parse_return(make({"x": 1}))


def test_foreign_currency_rejected():
    with pytest.raises(IngestionError):
        si.parse_return(make({"currency_code": "USD", "price": 5}))
