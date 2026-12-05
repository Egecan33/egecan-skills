import unittest

from orders import order_total


class OrderTotalTest(unittest.TestCase):
    def test_quantity_is_counted(self):
        self.assertEqual(order_total([(2.0, 3)]), 6.0)
