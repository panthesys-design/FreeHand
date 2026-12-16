import unittest

from slugify import slugify


class SlugifyTests(unittest.TestCase):
    def test_plain_words(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_runs_collapse_to_one_hyphen(self):
        self.assertEqual(slugify("a   b---c"), "a-b-c")

    def test_trailing_punctuation(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")

    def test_surrounding_spaces(self):
        self.assertEqual(slugify("  padded title  "), "padded-title")

    def test_empty(self):
        self.assertEqual(slugify(""), "")


if __name__ == "__main__":
    unittest.main()
