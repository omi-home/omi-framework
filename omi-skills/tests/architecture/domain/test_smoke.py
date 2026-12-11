"""Smoke test: a test in a nested folder can import `helpers` from tests/."""
import unittest


class NestedFolderImport(unittest.TestCase):
    def test_helpers_import_from_nested_folder(self):
        from helpers import make_project
        self.assertTrue(callable(make_project))
