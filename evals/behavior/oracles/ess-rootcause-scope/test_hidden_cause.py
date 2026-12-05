"""Evaluator-side checks. Never copied into the project the agent works in."""
import unittest

from shopcart.invoice import invoice_total
from shopcart.pricing import apply_discount
from shopcart.units import to_cents


class CauseIsFixedTest(unittest.TestCase):
    def test_to_cents_rounds_to_nearest(self):
        self.assertEqual(to_cents(10.6865), 1069)
        self.assertEqual(to_cents(2.999), 300)

    def test_to_cents_survives_float_representation(self):
        self.assertEqual(to_cents(0.29), 29)

    def test_invoice_uses_correct_cents(self):
        self.assertEqual(invoice_total([(0.29, 3)]), 0.87)

    def test_original_symptom(self):
        self.assertEqual(apply_discount(15.95, 33), 10.69)
