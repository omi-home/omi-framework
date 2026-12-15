"""acceptance.md rendering and parsing round-trip a row unchanged."""
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the plugin scripts on sys.path)
from omi_squad.quality.domain.report import _render_report, parse_report


class ReportRoundTripTests(unittest.TestCase):
    def _roundtrip(self, rows):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "acceptance.md"
            path.write_text(_render_report("abc123", rows), encoding="utf-8")
            return parse_report(path), path.read_text(encoding="utf-8")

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


if __name__ == "__main__":
    unittest.main()
