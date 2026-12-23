"""Report parsing of an engineer run (agents/domain/report)."""
import helpers  # noqa: F401
import tempfile
import unittest
from pathlib import Path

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
                      "skips": ["F-3"], "outside": {}, "already_fixed": [], "question": ""}),
            "outside": ("Status: DONE\nRuling: skip F-3 outside Files: omi-squad/x.py\n",
                        {"status": "DONE", "rulings": ["Ruling: skip F-3 outside Files: omi-squad/x.py"],
                         "skips": ["F-3"], "outside": {"F-3": "omi-squad/x.py"}, "already_fixed": [], "question": ""}),
            "outside without a path": ("Status: DONE\nRuling: skip F-3 outside Files:\nRuling: skip F-4 too wide\n",
                                      {"status": "DONE",
                                       "rulings": ["Ruling: skip F-3 outside Files:", "Ruling: skip F-4 too wide"],
                                       "skips": ["F-3", "F-4"], "outside": {}, "already_fixed": [], "question": ""}),
            "already fixed": ("Status: DONE\nRuling: skip F-3 already fixed\nRuling: skip F-4 too wide\n",
                              {"status": "DONE",
                               "rulings": ["Ruling: skip F-3 already fixed", "Ruling: skip F-4 too wide"],
                               "skips": ["F-3", "F-4"], "outside": {}, "already_fixed": ["F-3"],
                               "question": ""}),
            "already fixed with a full stop": ("Status: DONE\nRuling: skip F-3 already fixed.\n",
                                               {"status": "DONE", "rulings": ["Ruling: skip F-3 already fixed."],
                                                "skips": ["F-3"], "outside": {}, "already_fixed": ["F-3"],
                                                "question": ""}),
            "already fixed by an item": ("Status: DONE\nRuling: skip F-3 already fixed by OMI-470\n",
                                         {"status": "DONE",
                                          "rulings": ["Ruling: skip F-3 already fixed by OMI-470"],
                                          "skips": ["F-3"], "outside": {}, "already_fixed": ["F-3"],
                                          "question": ""}),
            "decision": ("Status: NEEDS_DECISION\nRulings: none\nQuestion: which table? I suggest orders.\n",
                         {"status": "NEEDS_DECISION", "rulings": [], "skips": [], "outside": {}, "already_fixed": [],
                          "question": "which table? I suggest orders."}),
            "empty": ("", {"status": None, "rulings": [], "skips": [], "outside": {}, "already_fixed": [], "question": ""}),
            "bad status": ("Status: FINISHED\n", {"status": None, "rulings": [], "skips": [], "outside": {}, "already_fixed": [],
                                                  "question": ""}),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name):
                self.path.write_text(text, encoding="utf-8")
                self.assertEqual(report.parse_report(self.path.read_text(encoding="utf-8")), {"proof": [], **expected})
        self.path.unlink()
        self.assertIsNone(report.parse_report("")["status"])

    def test_proof_lines(self):
        # Catches: proof lines lost, reordered or eating the question, or an empty proof taken for a given one.
        first, second = "a.py:3 limit removed -> t.py::T::test_limit failed", "b.py:9 refusal removed -> t.py::T::test_no failed"
        cases = {
            "two in order": (f"Proof: {first}\nProof:  {second} \n", [first, second]),
            "none with a reason": ("Proof: none (docs only)\n", ["none (docs only)"]),
            "bare none": ("Proof: none\n", []),
            "empty brackets": ("Proof: none ()\n", []),
            "empty": ("Proof:\n", []),
            "no line": ("", []),
        }
        for name, (lines, proof) in cases.items():
            with self.subTest(name):
                got = report.parse_report(f"Status: BLOCKED\nRulings: none\n{lines}Question: which table?\n")
                self.assertEqual((got["proof"], got["question"]), (proof, "which table?"))

    def test_cut_off_outcome_kind(self):
        # Catches: `cut_off` (a run cut off by the output limit, mapped by collect from the adapter's flag)
        # missing from the Outcome kind list, so nothing can carry it to the pipeline's one resume.
        outcome = report.Outcome("cut_off", "output limit: 32000 reasoning + 2 output tokens in one step")
        self.assertEqual(outcome.kind, "cut_off")


if __name__ == '__main__':
    unittest.main()
