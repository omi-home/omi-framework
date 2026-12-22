"""bugs: the title of a failed-criterion bug, and the open ones that block a quality control run."""
import unittest
from types import SimpleNamespace

import helpers  # noqa: F401  puts scripts/ on sys.path

from omi_squad.quality.use_cases.bugs import bug_title, open_qc_bugs


def _bug(key, title, status="open", kind="bug"):
    return {"key": key, "kind": kind, "title": title, "status": status}


class OpenQcBugs(unittest.TestCase):
    def test_title_is_the_one_create_bug_files(self):
        self.assertEqual(bug_title("OMI-9.1"), "Quality control OMI-9.1 failed")

    def test_only_the_exact_title_of_an_open_bug_counts(self):
        # Catches: a hand-filed "Quality control run is slow and failed", or a closed bug, blocking every run (F-157).
        items = [_bug("B-1", bug_title("OMI-9.1")),
                 _bug("B-2", "Quality control run is slow and failed"),
                 _bug("B-4", bug_title("OMI-9.2"), status="done"),
                 _bug("B-5", bug_title("OMI-9.3"), status="cancelled"),
                 _bug("B-6", bug_title("OMI-9.4"), kind="task")]
        board = SimpleNamespace(call=lambda *a, **k: items)
        self.assertEqual(open_qc_bugs(board, "repo"), ["B-1"])


if __name__ == "__main__":
    unittest.main()
