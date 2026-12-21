"""ledger_text: the ledger as grouped text."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.debt.domain.ledger_text import render  # noqa: E402


def r(path, line, ceiling, upgrade="", **extra):
    return {"path": path, "line": line, "ceiling": ceiling, "upgrade": upgrade, "no_trigger": not upgrade, **extra}


class LedgerText(unittest.TestCase):
    def test_groups_rows_by_file(self):
        # Catches: a file name repeated per row, a missing no-trigger tag, owner or summary line.
        text = render([r("a.py", 1, "x", "y", owner="Ann"), r("a.py", 5, "z"), r("b.py", 2, "w", "v")])
        self.assertEqual(text, "\n".join([
            "a.py", "  1: ceiling: x. upgrade: y. owner: Ann.", "  5: ceiling: z. [no-trigger]",
            "b.py", "  2: ceiling: w. upgrade: v.", "3 markers, 1 with no trigger."]))

    def test_empty_ledger(self):
        self.assertEqual(render([]), "No shortcut debt. Clean ledger.")


if __name__ == "__main__":
    unittest.main()
