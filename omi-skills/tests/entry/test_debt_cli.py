"""debt_cli: the shortcut ledger is built by a script, not by the model."""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

from helpers import SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
from omi_skills.entry.debt_cli import main  # noqa: E402


class DebtCli(unittest.TestCase):
    def test_missing_folder_is_an_error(self):
        # Catches: a mistyped folder reported as "Clean ledger".
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, None, {"src/a.py": "# shortcut: x, y\n"})
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--root", str(root), "nope"]), 2)


if __name__ == "__main__":
    unittest.main()
