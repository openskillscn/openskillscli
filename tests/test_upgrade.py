import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'cli'))

import unittest


class TestVersionCompare(unittest.TestCase):
    def test_newer_version_detected(self):
        from skills_upgrade import is_newer_version
        self.assertTrue(is_newer_version("2026.3.21", "2026.3.9"))

    def test_same_version_not_newer(self):
        from skills_upgrade import is_newer_version
        self.assertFalse(is_newer_version("2026.3.21", "2026.3.21"))

    def test_older_version_not_newer(self):
        from skills_upgrade import is_newer_version
        self.assertFalse(is_newer_version("2026.3.1", "2026.3.21"))

    def test_different_month(self):
        from skills_upgrade import is_newer_version
        self.assertTrue(is_newer_version("2026.4.1", "2026.3.21"))

    def test_parse_version_tuple(self):
        from skills_upgrade import parse_version
        self.assertEqual(parse_version("2026.3.21"), (2026, 3, 21))
        self.assertEqual(parse_version("2026.3.9"), (2026, 3, 9))

    def test_malformed_version_returns_zero(self):
        from skills_upgrade import parse_version
        self.assertEqual(parse_version("bad"), (0,))
        self.assertEqual(parse_version(""), (0,))


if __name__ == '__main__':
    unittest.main()
