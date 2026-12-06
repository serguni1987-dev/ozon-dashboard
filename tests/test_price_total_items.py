import unittest
from unitka import auto_repricer as ar


class FakeClient:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def _post(self, path, payload):
        self.calls.append((path, payload))
        return self.pages.pop(0)


def item(offer, price=100):
    return {"offer_id": offer, "price": {"price": str(price)}}


class DeclaredTotal(unittest.TestCase):
    def test_new_field_wins_over_legacy(self):
        self.assertEqual(ar.declared_total({"total_items": 5, "total": 9}), 5)

    def test_legacy_fallback_and_absent(self):
        self.assertEqual(ar.declared_total({"total": 4}), 4)
        self.assertIsNone(ar.declared_total({}))

    def test_digit_string_accepted(self):
        self.assertEqual(ar.declared_total({"total_items": "7"}), 7)

    def test_invalid_values_rejected(self):
        for bad in (-1, True, "abc", 1.5, [], {}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ar.declared_total({"total_items": bad})


class GetRealPrices(unittest.TestCase):
    def run_pages(self, offers, pages):
        client = FakeClient(pages)
        return ar.get_real_prices(client, offers), client

    def test_total_items_only(self):
        prices, _ = self.run_pages(["a", "b"], [{"items": [item("a", 10), item("b", 20)], "total_items": 2, "cursor": ""}])
        self.assertEqual(prices, {"a": 10.0, "b": 20.0})

    def test_legacy_total_only(self):
        prices, _ = self.run_pages(["a"], [{"items": [item("a")], "total": 1, "cursor": ""}])
        self.assertEqual(prices, {"a": 100.0})

    def test_no_counts_short_page_ok(self):
        prices, _ = self.run_pages(["a", "b"], [{"items": [item("a")], "cursor": ""}])
        self.assertEqual(prices, {"a": 100.0})

    def test_no_counts_full_page_without_cursor_rejected(self):
        with self.assertRaises(ValueError):
            self.run_pages(["a"], [{"items": [item("a")]}])

    def test_nonempty_cursor_on_last_page_is_ok_when_count_reached(self):
        prices, client = self.run_pages(["a", "b"], [{"items": [item("a"), item("b")], "total_items": 2, "cursor": "next-token"}])
        self.assertEqual(len(prices), 2)
        self.assertEqual(len(client.calls), 1)

    def test_multi_page_uses_cursor(self):
        pages = [{"items": [item("a")], "total_items": 2, "cursor": "c1"},
                 {"items": [item("b")], "total_items": 2, "cursor": "c2"}]
        prices, client = self.run_pages(["a", "b"], pages)
        self.assertEqual(set(prices), {"a", "b"})
        self.assertEqual([c[1]["cursor"] for c in client.calls], ["", "c1"])

    def test_unknown_total_follows_cursor_until_empty(self):
        pages = [{"items": [item("a")], "cursor": "c1"}, {"items": [], "cursor": ""}]
        prices, client = self.run_pages(["a", "b"], pages)
        self.assertEqual(set(prices), {"a"})
        self.assertEqual(len(client.calls), 2)

    def test_count_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            self.run_pages(["a", "b", "c"], [{"items": [item("a"), item("b")], "total_items": 3, "cursor": ""}])

    def test_more_than_declared_rejected(self):
        with self.assertRaises(ValueError):
            self.run_pages(["a", "b"], [{"items": [item("a"), item("b")], "total_items": 1, "cursor": ""}])

    def test_has_next_without_cursor_rejected(self):
        with self.assertRaises(ValueError):
            self.run_pages(["a", "b"], [{"items": [item("a")], "total_items": 2, "has_next": True, "cursor": ""}])

    def test_repeated_cursor_rejected(self):
        pages = [{"items": [item("a")], "total_items": 3, "cursor": "c1"},
                 {"items": [item("b")], "total_items": 3, "cursor": "c1"}]
        with self.assertRaises(ValueError):
            self.run_pages(["a", "b", "c"], pages)

    def test_total_change_between_pages_rejected(self):
        pages = [{"items": [item("a")], "total_items": 2, "cursor": "c1"},
                 {"items": [item("b")], "total_items": 3, "cursor": ""}]
        with self.assertRaises(ValueError):
            self.run_pages(["a", "b"], pages)

    def test_page_limit_guard(self):
        pages = [{"items": [item("a")], "total_items": 99, "cursor": "c%d" % i} for i in range(60)]
        with self.assertRaises(ValueError):
            self.run_pages(["a"] * 1 + ["b"], pages)

    def test_items_not_list_rejected(self):
        with self.assertRaises(ValueError):
            self.run_pages(["a"], [{"items": None, "total_items": 0}])

    def test_duplicate_offer_rejected_and_unrequested_ignored(self):
        with self.assertRaises(ValueError):
            self.run_pages(["a", "b"], [{"items": [item("a"), item("a")], "total_items": 2, "cursor": ""}])
        prices, _ = self.run_pages(["a", "b"], [{"items": [item("a"), item("zzz")], "total_items": 2, "cursor": ""}])
        self.assertEqual(prices, {"a": 100.0})

    def test_chunking_over_1000(self):
        offers = ["o%d" % i for i in range(1001)]
        pages = [{"items": [item(o) for o in offers[:1000]], "total_items": 1000, "cursor": ""},
                 {"items": [item(offers[1000])], "total_items": 1, "cursor": ""}]
        prices, client = self.run_pages(offers, pages)
        self.assertEqual(len(prices), 1001)
        self.assertEqual([c[1]["limit"] for c in client.calls], [1000, 1])
        self.assertTrue(all(c[0] == "/v5/product/info/prices" for c in client.calls))

    def test_empty_offer_list_makes_no_request(self):
        prices, client = self.run_pages([], [])
        self.assertEqual((prices, client.calls), ({}, []))


class Safety(unittest.TestCase):
    def test_apply_still_blocked(self):
        with self.assertRaises(SystemExit):
            ar.main(["--apply"])


if __name__ == "__main__":
    unittest.main()
