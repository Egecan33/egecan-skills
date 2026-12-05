import unittest

from shopcart.legacy_report import Report, report2


class ReportTest(unittest.TestCase):
    def test_report_lists_rows_and_total(self):
        text = Report([("pens", 2.5), ("ink", 4.0)])
        self.assertIn("pens: $2.50", text)
        self.assertIn("Total: $6.50", text)

    def test_report2_skips_zero_rows(self):
        self.assertNotIn("void", report2([("pens", 2.5), ("void", 0)]))
