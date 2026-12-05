import unittest

from shopcart.invoice import invoice_total


class InvoiceTotalTest(unittest.TestCase):
    def test_sums_lines(self):
        self.assertEqual(invoice_total([(2.5, 2), (1.25, 4)]), 10.0)

    def test_adds_tax(self):
        self.assertEqual(invoice_total([(10.0, 1)], tax_percent=20), 12.0)
