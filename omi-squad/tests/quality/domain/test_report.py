"""acceptance.md rendering and parsing round-trip a row unchanged."""
import unittest

import helpers  # noqa: F401  (puts the plugin scripts on sys.path)
from omi_squad.quality.domain.report import _criterion_sources, _render_report, parse_report, partial_line, stand_in


class ReportRoundTripTests(unittest.TestCase):
    def _roundtrip(self, rows):
        text = _render_report("abc123", rows)
        return parse_report(text), text

    def _row(self, text):
        return {"id": "OMI-1.1", "result": "PASS", "evidence": "ran it", "expected_vs_seen": "",
                "files": "", "accepted": None, "text": text}

    def test_pipe_text_round_trips(self):
        # Catches (fix-1 #1): a criterion containing `|` (this plan's own table bullet becomes one
        # through the plan fallback) parsed back cut off, so its PASS never carried over and the
        # release notes printed the truncated text.
        text = "a table `| id | result |` here"
        rows, _ = self._roundtrip([self._row(text)])
        self.assertEqual(rows[0]["text"], text)
        self.assertEqual(rows[0]["result"], "PASS")

    def test_text_named_text_round_trips(self):
        # Catches (fix-1 #8): a criterion whose text is literally "text" blanked by the header check.
        rows, _ = self._roundtrip([self._row("text")])
        self.assertEqual(rows[0]["text"], "text")

    def test_multiline_text_stays_one_line(self):
        # Catches (fix-1 #5): a multi-line Success paragraph written raw broke the table row across
        # lines, so the parsed text was only its first line.
        rows, rendered = self._roundtrip([self._row("first line\nsecond line")])
        row_lines = [line for line in rendered.splitlines() if line.startswith("| OMI-1.1")]
        self.assertEqual(len(row_lines), 1)
        self.assertEqual(" ".join(rows[0]["text"].split()), "first line second line")

    def test_criterion_sources_uses_the_last_from_and_skips_missing_ones(self):
        text = ("- OMI-1.1: It runs (from docs/specs/s.md:Acceptance criteria)\n"
                "- OMI-1.2: wording (from old.md) (from docs/specs/s.md:Success)\n"
                "- OMI-1.3: no source\n")
        self.assertEqual(_criterion_sources(text),
                         {"OMI-1.1": "docs/specs/s.md:Acceptance criteria",
                          "OMI-1.2": "docs/specs/s.md:Success"})


class PartialLine(unittest.TestCase):
    def test_returns_the_whole_partial_line(self):
        text = ("develop: abc123\n"
                "partial: 1 of 2 criteria kept\n\n"
                "| id | result | evidence | expected vs seen | files |\n")
        self.assertEqual(partial_line(text), "partial: 1 of 2 criteria kept")

    def test_none_without_a_partial_line(self):
        self.assertIsNone(partial_line("develop: abc123\n\n| id | result |\n"))


class StandIn(unittest.TestCase):
    def test_only_a_pass_marked_as_not_on_real_docker(self):
        # Catches: a stand-in check that reads as a real one because the agent formatted the mark.
        for result, evidence, want in (("PASS", "not on real Docker: x", True),
                                       ("PASS", "`not on real Docker:` x", True),
                                       ("PASS", " **Not on real docker:** x", True),
                                       ("FAIL", "not on real Docker: x", False),
                                       ("CANNOT_CHECK", "not on real Docker: x", False),
                                       ("PASS", "ran it, not on real Docker: x", False),
                                       ("PASS", "ran it", False)):
            with self.subTest(result=result, evidence=evidence):
                self.assertIs(stand_in({"result": result, "evidence": evidence}), want)


if __name__ == "__main__":
    unittest.main()
