import unittest

from textkit.urls import article_path, user_path


class UrlPathTest(unittest.TestCase):
    def test_user_path_keeps_underscores(self):
        self.assertEqual(user_path("ada_lovelace"), "/u/ada_lovelace")

    def test_user_path_lowercases(self):
        self.assertEqual(user_path("Grace Hopper"), "/u/grace-hopper")

    def test_article_path(self):
        self.assertEqual(article_path("Release notes", 12), "/a/12-release-notes")
