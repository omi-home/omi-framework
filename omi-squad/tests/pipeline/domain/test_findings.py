"""Finding lines, the "Previous findings" section of a re-review, and run file names."""
import unittest

import helpers  # noqa: F401
from omi_squad.pipeline.domain.findings import (FINDING, _NOT_CLOSED, _OPEN_END, _closed, _numbered, _slug,
                                                 has_findings, new_findings, repeated_files, unread_verdict)


class FindingLine(unittest.TestCase):
    def test_formats_reviewers_write(self):
        # Catches: `L9-L22`, emoji or bulleted findings not stopping the run, so they merge unseen (first real run).
        for line in ("a.go:L1: risk: x", "internal/o.go:L9-L22: nit: x", "- `a.go:L3-4: \U0001F535 nit: x`"):
            self.assertTrue(FINDING.search("prose\n" + line), line)
        self.assertIsNone(FINDING.search("No findings.\nVerdict: Ship."))

    def test_several_places_count(self):
        # Catches: `a.go:L27,L33: risk: x` read as prose, so an open risk merged unseen (OMI-474, OMI-411).
        for line in ("a.go:L27,L33: risk: x", "a.go:L11-19,L45: bug: x", "a.go:L4, L9-L12: nit: x"):
            self.assertEqual(len(new_findings(line)), 1, line)


class UnreadVerdict(unittest.TestCase):
    def test_fix_verdict_above_an_unreadable_line(self):
        # Catches: a `fix` verdict whose finding line no pattern reads merging unseen.
        for verdict in ("Verdict: fix", "**Verdict: Fix**", "**Verdict:** FIX", "- Verdict: fix."):
            self.assertTrue(unread_verdict(verdict + "\n\na.go line 3 - risk - x\n"), verdict)

    def test_unreadable_line_beside_a_nit_stops(self):
        # Catches: `b.go:L27 & L33: risk: y` beside a counted nit (or a fix verdict) merging unseen.
        self.assertTrue(unread_verdict("Verdict: fix 1 and 2\n\na.go:L1: nit: x\nb.go:L27 & L33: risk: y\n"))
        self.assertTrue(unread_verdict("a.go:L1: nit: x\nb.go:L27 & L33: risk: y\n"))

    def test_unreadable_line_in_previous_findings_is_ignored(self):
        self.assertFalse(unread_verdict("a.go:L1: nit: x\n\n## Previous findings\n\nb.go:L27 & L33: risk: y\n"))

    def test_prose_is_not_a_finding(self):
        self.assertFalse(unread_verdict("a.go:L1: nit: x\nThe risk of L12 is low: see the bug tracker.\n"))
        self.assertFalse(unread_verdict("Verdict: fix\n\na.go:L1: nit: x\n"))   # nit-only still merges

    def test_other_reviews_are_read(self):
        self.assertFalse(unread_verdict("No findings.\nVerdict: Ship.\n"))
        self.assertFalse(unread_verdict("Verdict: fix\n\na.go:L1: nit: x\n"))   # counted nits still merge
        self.assertFalse(unread_verdict("a.go line 3 - risk - x\n"))   # no verdict


class HasFindings(unittest.TestCase):
    def test_no_findings(self):
        self.assertFalse(has_findings("No findings.\n"))

    def test_a_restated_previous_finding_is_ignored(self):
        # Catches: a re-review that marks an old finding fixed counted as a new finding.
        old = "a.go:L3: bug: x\n"
        text = "No new findings.\n\n## Previous findings\n\na.go:L3: bug: x (fixed)\n"
        self.assertFalse(has_findings(text, old))

    def test_a_new_finding_inside_the_previous_section_counts(self):
        # Catches: any line in the "Previous findings" section skipped, so a new finding there merges unseen.
        text = "## Previous findings\n\nb.go:L9: risk: new\n"
        self.assertTrue(has_findings(text, "a.go:L3: bug: x\n"))

    def test_the_section_ends_at_the_next_heading(self):
        text = "## Previous findings\n\na.go:L3: bug: x\n\n## Other\n\na.go:L3: bug: x\n"
        self.assertTrue(has_findings(text, "a.go:L3: bug: x\n"))

    def test_closed_finding_after_a_dash_is_ignored_even_at_a_new_line(self):
        # Catches: a closed previous finding moved to a new line stopping the task (OMI-663, OMI-666).
        text = "## Previous findings\n\n- a.go:L9: q: may two commits stay? — fixed\n"
        self.assertFalse(has_findings(text, "a.go:L5: q: may two commits stay?\n"))

    def test_answered_in_parentheses_is_ignored(self):
        text = "## Previous findings\n\n- a.go:L9: q: may two commits stay? (answered in fix-1)\n"
        self.assertFalse(has_findings(text, "a.go:L5: q: may two commits stay?\n"))

    def test_last_word_closed_is_ignored(self):
        text = "## Previous findings\n\n- a.go:L9: risk: no limit. Closed.\n"
        self.assertFalse(has_findings(text, "a.go:L5: q: no limit?\n"))

    def test_not_fixed_inside_the_section_counts(self):
        text = "## Previous findings\n\n- a.go:L9: risk: no limit — not fixed\n"
        self.assertEqual(new_findings(text, "a.go:L5: q: no limit?\n"),
                         [("risk", "- a.go:L9: risk: no limit — not fixed")])

    def test_still_open_inside_the_section_counts(self):
        text = "## Previous findings\n\n- a.go:L9: risk: no limit — still open\n"
        self.assertEqual(new_findings(text, "a.go:L5: q: no limit?\n"),
                         [("risk", "- a.go:L9: risk: no limit — still open")])

    def test_fixed_in_the_middle_of_a_finding_counts(self):
        text = "## Previous findings\n\n- a.go:L9: risk: a fixed size buffer overflows\n"
        self.assertEqual(new_findings(text, "a.go:L5: q: size?\n"),
                         [("risk", "- a.go:L9: risk: a fixed size buffer overflows")])

    def test_a_closed_line_outside_the_section_counts(self):
        text = "a.go:L9: risk: no limit — fixed\n\n## Previous findings\n\n- a.go:L5: q: no limit? — fixed\n"
        self.assertEqual(new_findings(text, "a.go:L5: q: no limit?\n"),
                         [("risk", "a.go:L9: risk: no limit — fixed")])

    def test_closed_marker_positions(self):
        # Catches: `_closed` not reading a marker at the start, after a bracket, colon, arrow or ` - `.
        for line in ("- fixed: a.go:L9: risk: x", "* closed: a.go:L9: risk: x",
                     "- a.go:L9: risk: x [answered]", "a.go:L9: risk: closed",
                     "- a.go:L9: risk: x → fixed", "- a.go:L9: risk: x - closed"):
            with self.subTest(line):
                self.assertTrue(_closed(line), line)


class ClosedFindings(unittest.TestCase):
    PREVIOUS = "a.go:L5: q: previous?\n"

    def _counts(self, line):
        return new_findings(f"## Previous findings\n\n{line}\n", self.PREVIOUS)

    def test_unfixed_last_word_counts(self):
        # Catches: `_CLOSED_LAST` matching a word that only ends in `fixed` (OMI-694 review finding 1).
        line = "- a.go:L9: risk: no limit — unfixed"
        self.assertEqual(self._counts(line), [("risk", line)])

    def test_unanswered_last_word_counts(self):
        line = "- a.go:L9: q: question left unanswered"
        self.assertEqual(self._counts(line), [("q", line)])

    def test_not_prefixed_last_word_counts(self):
        line = "- a.go:L9: risk: names are not prefixed"
        self.assertEqual(self._counts(line), [("risk", line)])

    def test_fixed_after_the_severity_colon_counts(self):
        # Catches: the severity's `:` being read as the closing `:` marker (OMI-694 review finding 2).
        line = "- a.go:L9: risk: fixed size buffer overflows"
        self.assertEqual(self._counts(line), [("risk", line)])

    def test_never_closed_counts(self):
        line = "- a.go:L9: risk: rows are never closed"
        self.assertEqual(self._counts(line), [("risk", line)])

    def test_not_yet_fixed_counts(self):
        line = "- a.go:L9: risk: no limit — not yet fixed"
        self.assertEqual(self._counts(line), [("risk", line)])

    def test_fixed_marker_stays_closed(self):
        line = "- a.go:L9: risk: no limit — fixed"
        self.assertEqual(self._counts(line), [])

    def test_ending_marker_closes_whatever_the_text_says(self):
        # Catches: `never closed` in the finding text read as open though the line ends in `— fixed`.
        for line in ("- a.go:L9: risk: rows are never closed — fixed",
                     "- a.go:L9: risk: rows are never closed (fixed)."):
            with self.subTest(line):
                self.assertEqual(self._counts(line), [])

    def test_open_text_at_the_end_is_not_a_marker(self):
        for line in ("- a.go:L9: risk: rows are never closed",
                     "- a.go:L9: risk: the leak — not fixed",
                     "- a.go:L9: risk: the leak — still open"):
            with self.subTest(line):
                self.assertEqual(self._counts(line), [("risk", line)])

    def test_half_fixed_finding_counts(self):
        # Catches: `fixed` inside a parenthetical or a middle clause read as closing the finding.
        for line in ("- a.go:L9: risk: the leak (fixed on Linux, still open on Windows)",
                     "- a.go:L9: risk: the leak (fixed for x.go, not fixed for y.go)",
                     "- a.go:L9: risk: the lock is not fixed when the file is closed"):
            with self.subTest(line):
                self.assertEqual(self._counts(line), [("risk", line)])

    def test_bare_or_bracketed_ending_marker_closes(self):
        for line in ("- a.go:L9: risk: the leak is fixed",
                     "- a.go:L9: risk: the leak (fixed in abc123)"):
            with self.subTest(line):
                self.assertEqual(self._counts(line), [])

    def test_not_closed_with_a_fix_commit_at_the_end_is_closed(self):
        line = "- a.go:L9: risk: the leak is not closed (fixed in abc1234)"
        self.assertEqual(self._counts(line), [])

    def test_not_closed_with_a_year_at_the_end_stays_open(self):
        # Catches (F-394): `(fixed in 2026)` names a date, not a commit: the finding stays open.
        line = "- a.go:L9: risk: the leak is not closed (fixed in 2026)"
        self.assertEqual(self._counts(line), [("risk", line)])

    def test_partly_partially_and_not_fully_fixed_are_open(self):
        for tail in ("— partly fixed", "— partially fixed", "— not fully fixed"):
            line = f"- a.go:L9: risk: the leak {tail}"
            with self.subTest(line):
                self.assertEqual(self._counts(line), [("risk", line)])
                self.assertIsNotNone(_OPEN_END.search(line))
                self.assertIsNotNone(_NOT_CLOSED.search(line))


class NewFindings(unittest.TestCase):
    def test_new_findings_severity(self):
        self.assertEqual(
            new_findings("a.go:L1: risk: x\n- `b.go:L3-4: 🔵 nit: y`"),
            [("risk", "a.go:L1: risk: x"), ("nit", "- `b.go:L3-4: 🔵 nit: y`")])

    def test_new_findings_matches_has_findings(self):
        # Catches: new_findings counting a line has_findings ignores (or missing one it counts).
        old = "a.go:L3: bug: x\n"
        for text in ("No findings.\n", "a.go:L1: nit: a\n",
                     "## Previous findings\n\na.go:L3: bug: x (fixed)\n",
                     "## Previous findings\n\nb.go:L9: risk: new\n"):
            self.assertEqual(bool(new_findings(text, old)), has_findings(text, old), text)


class RepeatedFiles(unittest.TestCase):
    def test_a_risk_in_a_file_in_both_reviews(self):
        self.assertEqual(repeated_files("a.py:L2: risk: new\n", "a.py:L1: risk: old\n"), ["a.py"])

    def test_bugs_in_two_files_are_sorted(self):
        self.assertEqual(repeated_files("b.py:L2: bug: new\na.py:L2: bug: new\n",
                                        "a.py:L1: bug: old\nb.py:L1: bug: old\n"), ["a.py", "b.py"])

    def test_a_risk_in_another_file_is_not_repeated(self):
        self.assertEqual(repeated_files("b.py:L2: risk: new\n", "a.py:L1: risk: old\n"), [])

    def test_a_nit_then_a_risk_is_not_repeated(self):
        self.assertEqual(repeated_files("a.py:L2: risk: new\n", "a.py:L1: nit: old\n"), [])

    def test_a_first_review_has_none(self):
        self.assertEqual(repeated_files("a.py:L2: risk: new\n"), [])

    def test_a_line_without_a_file_counts_for_none(self):
        self.assertEqual(repeated_files("L2: risk: new\n", "L1: risk: old\n"), [])

    def test_a_line_naming_outside_files_is_skipped(self):
        # Catches: an outside-Files risk line counted as a repeated file (OMI-841).
        self.assertEqual(
            repeated_files("a.py:L3: risk: x. outside Files: b.py\nc.py:L2: bug: y\n",
                           "a.py:L3: risk: x. outside Files: b.py\nd.py:L2: bug: z\n"), [])

    def test_a_plain_risk_in_a_file_in_both_reviews(self):
        self.assertEqual(repeated_files("a.py:L3: risk: x\n", "a.py:L3: risk: x\n"), ["a.py"])


class FindingBoardParity(unittest.TestCase):
    def test_squad_and_board_agree_on_finding_lines(self):
        # Catches: a line new_findings returns that `finding add --from` rejects (or the reverse), so a
        # nit-only review merges a line the board refused to record, or a risk line merges unseen.
        import sys
        from pathlib import Path
        board_scripts = Path(__file__).resolve().parents[3].parent / "omi-board" / "scripts"
        sys.path.insert(0, str(board_scripts))
        from omi_board.findings.domain.quick_format import parse_quick
        from omi_board.shared.domain.errors import BoardError
        lines = ("a.go:L1: nit: x", "- `b.go:L3-4: 🔵 nit: y`", "`c.go:L2: nit: z`",
                 "C:/x.go:L1: nit: w", "a`b.go:L1: nit: x",
                 "a.go:L1: nit: `code` inside", "* a.go:L9-L22: risk: x",
                 "a.go:L27,L33: risk: x", "a.go:L11-19,L45: bug: x", "a.go:L4, L9-L12: nit: x")
        for line in lines:
            self.assertEqual(bool(new_findings(line)), bool(parse_quick(line, None)), line)
        # A file-less line counts on neither side without a --file default: the board refuses it.
        self.assertTrue(new_findings("L12: nit: x"))
        with self.assertRaises(BoardError):
            parse_quick("L12: nit: x", None)


class RunFileNames(unittest.TestCase):
    def test_numbered_takes_the_first_free_number(self):
        self.assertEqual(_numbered(set(), "gate-fail"), "gate-fail-1.md")
        self.assertEqual(_numbered({"gate-fail-1.md", "gate-fail-2.md", "conflict-1.md"}, "gate-fail"),
                         "gate-fail-3.md")

    def test_slug(self):
        self.assertEqual((_slug("sandbox/api"), _slug("")), ("sandbox--api", "root"))


if __name__ == "__main__":
    unittest.main()
