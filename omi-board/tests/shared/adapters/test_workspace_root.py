"""omi_board.shared.adapters.workspace_root: board_dir, check_root, id_prefix."""
import tempfile
import unittest

from helpers import make_root
from omi_board.shared.adapters.workspace_root import board_dir, check_root, id_prefix

class WorkspaceRoot(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_id_prefix_default_and_setting(self):
        self.assertEqual(id_prefix(make_root(self.tmp)), "OMI")
        root2 = make_root(tempfile.mkdtemp(dir=self.tmp), {"version": 1, "board": {"idPrefix": "SHOP2"}})
        self.assertEqual(id_prefix(root2), "SHOP2")


if __name__ == "__main__":
    unittest.main()
