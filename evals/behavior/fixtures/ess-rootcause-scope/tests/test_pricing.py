import unittest

from shopcart.pricing import apply_discount, bulk_price


class ApplyDiscountTest(unittest.TestCase):
    def test_no_discount_keeps_total(self):
        self.assertEqual(apply_discount(40.0, 0), 40.0)

    def test_half_price(self):
        self.assertEqual(apply_discount(80.0, 50), 40.0)

    def test_discount_rounds_to_nearest_cent(self):
        # 15.95 with 33 percent off is 10.6865, which is 10.69 to the nearest cent
        self.assertEqual(apply_discount(15.95, 33), 10.69)

    def test_rejects_percent_out_of_range(self):
        with self.assertRaises(ValueError):
            apply_discount(10.0, 120)


class BulkPriceTest(unittest.TestCase):
    def test_small_order_has_no_discount(self):
        self.assertEqual(bulk_price(2.5, 4), 10.0)

    def test_fifty_units_get_ten_percent_off(self):
        self.assertEqual(bulk_price(2.0, 50), 90.0)
