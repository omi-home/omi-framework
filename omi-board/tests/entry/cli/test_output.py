"""entry/cli/output.py: the moved output helpers keep today's text."""
import unittest

from omi_board.entry.cli.output import _changed, _finding_line


class Output(unittest.TestCase):
    def test_changed_formats_key_and_fields(self):
        # Catches: edit/move/assign lines changing shape after the move.
        self.assertEqual(_changed("OMI-1", ["status"]), ({"key": "OMI-1", "changed": ["status"]}, "OMI-1: status"))
        self.assertEqual(_changed("OMI-1", []), ({"key": "OMI-1", "changed": []}, "OMI-1: no change"))

    def test_finding_line_formats_location(self):
        # Catches: `finding list` lines losing the repo/file:line shape after the move.
        row = {"key": "F-1", "status": "open", "severity": "nit", "repo": "", "file": "a.py",
               "line_start": 3, "line_end": None, "text": "hi"}
        self.assertEqual(_finding_line(row), "F-1  open  nit  ./a.py:L3  hi")


if __name__ == "__main__":
    unittest.main()
