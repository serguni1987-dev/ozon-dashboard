import unittest

from unitka.unit_core import _commission_block


class CommissionBlockTest(unittest.TestCase):
    def test_nested_format(self):
        j = {"delivery_commission": {"amount": "10", "quantity": "2"}}
        self.assertEqual(_commission_block(j, "delivery_commission"), {"amount": "10", "quantity": "2"})

    def test_flat_format(self):
        j = {"delivery_commission_amount": "10", "delivery_commission_quantity": "2",
             "return_commission_amount": "3", "item_sku": "1"}
        self.assertEqual(_commission_block(j, "delivery_commission"), {"amount": "10", "quantity": "2"})
        self.assertEqual(_commission_block(j, "return_commission"), {"amount": "3"})

    def test_nested_wins_over_flat(self):
        j = {"delivery_commission": {"amount": "1"}, "delivery_commission_amount": "9"}
        self.assertEqual(_commission_block(j, "delivery_commission"), {"amount": "1"})

    def test_missing_or_bad_input(self):
        self.assertEqual(_commission_block({}, "delivery_commission"), {})
        self.assertEqual(_commission_block([], "delivery_commission"), {})
        self.assertEqual(_commission_block({"delivery_commission": None}, "delivery_commission"), {})
