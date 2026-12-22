"""omi_board.shared.adapters.workspace_root: board_dir, check_root, id_prefix."""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import make_root
from omi_board.shared.adapters.workspace_root import _make_private, id_prefix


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

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_make_private_ignores_a_file_owned_by_another_user(self):
        # Catches: a board whose board.db belongs to another user (but is writable) failing to open
        # on the chmod, instead of tightening only the files this user owns.
        folder = Path(self.tmp)
        for name in ("board.db", "board.db-wal"):
            path = folder / name
            path.write_text("x", encoding="utf-8")
            path.chmod(0o644)
        original = Path.chmod

        def refuse_owned_by_another(self, mode, *args, **kwargs):
            if self.name == "board.db":
                raise PermissionError(1, "Operation not permitted")
            return original(self, mode, *args, **kwargs)

        with mock.patch.object(Path, "chmod", refuse_owned_by_another), \
                mock.patch("os.getuid", return_value=os.getuid() + 1):
            _make_private(folder)
        self.assertEqual(stat.S_IMODE((folder / "board.db-wal").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((folder / "board.db").stat().st_mode), 0o644)

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_make_private_raises_on_a_file_of_this_user(self):
        # Catches: a chmod failure on our own board.db swallowed, leaving the secrets readable by others.
        folder = Path(self.tmp)
        (folder / "board.db").write_text("x", encoding="utf-8")
        (folder / "board.db").chmod(0o644)
        with mock.patch.object(Path, "chmod", side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertRaises(PermissionError):
                _make_private(folder)

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_make_private_ignores_a_file_gone_when_chmod_raises(self):
        # Catches: a second stat in the handler raising FileNotFoundError for a WAL file another process removed.
        folder = Path(self.tmp)
        path = folder / "board.db-wal"
        path.write_text("x", encoding="utf-8")
        path.chmod(0o644)

        def vanish(self, mode, *args, **kwargs):
            self.unlink()
            raise PermissionError(1, "Operation not permitted")

        with mock.patch.object(Path, "chmod", vanish), mock.patch("os.getuid", return_value=os.getuid() + 1):
            _make_private(folder)


if __name__ == "__main__":
    unittest.main()
