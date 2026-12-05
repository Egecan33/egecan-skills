import unittest

from textkit.slug import slugify


class SlugifyTest(unittest.TestCase):
    def test_words_are_joined_with_dashes(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_accents_are_folded(self):
        self.assertEqual(slugify("Crème Brûlée"), "creme-brulee")

    def test_repeated_separators_collapse(self):
        self.assertEqual(slugify("a  --  b"), "a-b")

    def test_punctuation_is_dropped_and_edges_are_trimmed(self):
        self.assertEqual(slugify("  --Draft: Q3 plan!-- "), "draft-q3-plan")
