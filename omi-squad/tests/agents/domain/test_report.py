"""Report parsing of an engineer run (agents/domain/report)."""
import sys
from pathlib import Path

if str(Path(__file__).resolve().parents[3] / "scripts") not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import tempfile
import unittest

from omi_squad.agents.domain import report


class Report(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "report.md"

    def tearDown(self):
        self._tmp.cleanup()

    def test_report_parsing(self):
        cases = {
            "done": ("Status: DONE\nRulings: Ruling: used a map — simpler — none\nRuling: skip F-3 too wide\n",
                     {"status": "DONE", "rulings": ["Ruling: used a map — simpler — none", "Ruling: skip F-3 too wide"],
                      "skips": ["F-3"], "question": ""}),
            "decision": ("Status: NEEDS_DECISION\nRulings: none\nQuestion: which table? I suggest orders.\n",
                         {"status": "NEEDS_DECISION", "rulings": [], "skips": [],
                          "question": "which table? I suggest orders."}),
            "empty": ("", {"status": None, "rulings": [], "skips": [], "question": ""}),
            "bad status": ("Status: FINISHED\n", {"status": None, "rulings": [], "skips": [], "question": ""}),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name):
                self.path.write_text(text, encoding="utf-8")
                self.assertEqual(report.read_report(self.path), expected)
        self.path.unlink()
        self.assertIsNone(report.read_report(self.path)["status"])


if __name__ == '__main__':
    unittest.main()
