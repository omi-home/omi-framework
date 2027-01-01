"""lint_result: which violations refuse a change, and the text the engineer gets."""
import unittest

from fake_ports import lint_payload, violation
from omi_squad.pipeline.domain.lint_result import (blocking, gate_text, linter_output, names_path, removed_comment_lines,
                                                  returnable, review_lines, ruled_comments, unproven, untested_lines)


class LintResult(unittest.TestCase):
    def test_new_violations_block_only_in_mode_block(self):
        # Catches: a project in mode `warn` refused for its tree, or the change's own rules let through there.
        change, new = violation("lost-tests", "t.py"), violation("layout", "a.go")
        self.assertEqual(blocking(lint_payload(change, new=[new])), [change, new])
        self.assertEqual(blocking(lint_payload(change, new=[new], mode="warn")), [change])

    def test_returnable_leaves_out_what_only_main_can_settle(self):
        # Catches: an uncollected test or an explained file sent back to the engineer, an unexplained one kept.
        lost, scope = violation("lost-tests", "b.go"), violation("scope", "b.go")
        result = lint_payload(violation("uncollected-test", "t.py"), lost, scope, new=[violation("layout", "a.go")])
        self.assertEqual(returnable(result, ["Ruling: b.go holds the wiring"]), [lost, *result["new"]])
        self.assertEqual(returnable(result, ["Ruling: lib/b.go holds the wiring"]), [lost, scope, *result["new"]])
        self.assertEqual(returnable({**result, "mode": "warn"}, []), [lost, scope])

    def test_returnable_leaves_out_only_the_scope_omi_lint_calls_ruled(self):
        # Catches: a ruled path beside one that is not, or the report's rulings read instead of omi-lint's.
        lost = violation("lost-tests", "b.go")
        scope, other = violation("scope", "b.go"), violation("scope", "c.go")
        result = lint_payload(lost, scope, other, ruled=[scope], new=[violation("layout", "a.go")])
        self.assertEqual(returnable(result, ["Ruling: c.go needed for the wiring"]), [lost, other, *result["new"]])
        self.assertEqual(returnable({**result, "mode": "warn"}, []), [lost, other])

    def test_refused_rulings_return_the_scope_violation(self):
        # Catches: a comment ruling or a reasonless ruling excusing a file omi-lint calls unruled.
        scope = violation("scope", "b.go")
        result = lint_payload(scope, ruled=[])
        for ruling in ("Ruling: comment b.go gone", "Ruling: b.go"):
            with self.subTest(ruling):
                self.assertEqual(returnable(result, [ruling]), [scope])

    def test_names_path_only_whole(self):
        for ruling, named in (("needs b.go.", True), ("needs `b.go`, sorry", True), ("needs lib/b.go", False),
                              ("needs b.go/x", False), ("needs b.gox", False), ("needs bxgo", False)):
            with self.subTest(ruling):
                self.assertEqual(names_path(ruling, "b.go"), named)

    def test_linter_output_is_a_fenced_block_or_nothing(self):
        self.assertEqual(linter_output(lint_payload(linter_output="a\nb")),
                         ["Last lines of the linters:", "```", "a\nb", "```"])
        self.assertEqual(linter_output(lint_payload()), [])

    def test_gate_text_with_and_without_a_line(self):
        self.assertEqual(
            gate_text([violation("hidden-test", "t/test_a.py", "pytest cannot collect test_b", line=12, fix="move it"),
                       violation("lost-tests", "a_test.go", "loses 5 test definitions (-5 +0)", fix="restore them")]),
            "The gate refused the change:\n"
            "- t/test_a.py:12: [hidden-test] pytest cannot collect test_b → move it\n"
            "- a_test.go: [lost-tests] loses 5 test definitions (-5 +0) → restore them\n"
            "Fix them and commit.")

    def test_review_lines_for_clean_and_off_groups(self):
        # Catches: the reviewer told to skip a group that did not run, or not told that one is theirs.
        clean = [{"group": "layout", "checks": "file and folder names"}, {"group": "scope", "checks": "files outside"}]
        ran = ["omi-lint ran these rules on this diff without a violation; do not look for them again:",
               "- layout: file and folder names", "- scope: files outside"]
        off = ["These groups are off, so they are yours to check:", "- architecture", "- proof"]
        names = ["architecture", "proof"]
        for groups, expected in (({"clean": clean, "off": names}, ran + off), ({"clean": clean, "off": []}, ran),
                                 ({"clean": [], "off": names}, off), ({"clean": [], "off": []}, []), (None, [])):
            with self.subTest(groups=groups):
                self.assertEqual(review_lines(groups), expected)

    def test_linters_off_is_told_apart_from_the_groups_to_check(self):
        # Catches: the reviewer asked to run linters, which it cannot, or a heading with no group under it.
        heading = "These groups are off, so they are yours to check:"
        none_ran = ("omi-lint ran no linter (the settings name none for the changed apps); "
                    "a linter inside a test command shows in the gate logs.")
        for off, expected in ((["linters", "architecture"], [heading, "- architecture", none_ran]),
                              (["linters"], [none_ran]), (["architecture"], [heading, "- architecture"])):
            with self.subTest(off=off):
                self.assertEqual(review_lines({"clean": [], "off": off}), expected)

    def test_untested_lines_name_each_place(self):
        head = ("Added lines no test the gate ran covers (a report, not a refusal; a missing test for a branch "
                "that matters is a `risk`):")
        place = violation("untested-lines", "a.go", "no test runs lines 3-4", line=3)
        self.assertEqual(untested_lines([]), [])
        self.assertEqual(untested_lines([place]), [head, "- a.go: no test runs lines 3-4"])

    def test_untested_lines_stop_at_30(self):
        # Catches: a large untested change flooding the review request, or places dropped without saying so.
        places = [violation("untested-lines", f"a{i}.go", "no test runs line 1", line=1) for i in range(31)]
        out = untested_lines(places)
        self.assertEqual(out[1:], [f"- a{i}.go: no test runs line 1" for i in range(30)]
                         + ["- and 1 more, see summary.md"])
        self.assertEqual(len(untested_lines(places[:30])), 31)

    def test_unproven_names_each_branch_and_works_without_the_key(self):
        # Catches: an older omi-lint's JSON without `unproven` breaking the gate, or branches left unnamed.
        branch = violation("unproven-branch", "a.py", "new refusal branch has no Proof line", line=4,
                           fix="prove it, or say in the report why it needs no proof")
        self.assertEqual(unproven(lint_payload(unproven=[branch])),
                         ["a.py:4: [unproven-branch] new refusal branch has no Proof line "
                          "→ prove it, or say in the report why it needs no proof"])
        self.assertEqual(unproven(lint_payload()), [])
        self.assertEqual(unproven({"unproven": []}), [])

    def test_ruled_comments_are_the_excused_lost_comments(self):
        # Catches: an excused file outside Files read as a removed comment, or an omi-lint from before `ruled`
        # breaking the gate.
        comment = violation("lost-comments", "a.go", "loses 1 comment or docstring lines (-1 +0)")
        scope = violation("scope", "b.go", "is outside the task's Files")
        self.assertEqual(ruled_comments(lint_payload(scope, ruled=[scope, comment])),
                         ["a.go: [lost-comments] loses 1 comment or docstring lines (-1 +0) → fix it"])
        self.assertEqual(ruled_comments(lint_payload()), [])

    def test_removed_comment_lines(self):
        # Catches: an empty heading in the review request, or the removed comments not named.
        self.assertEqual(removed_comment_lines([]), [])
        self.assertEqual(removed_comment_lines(["a.go: [lost-comments] x → y"]),
                         ["Comments the engineer removed with a reason (a comment that was still true is a `risk`):",
                          "- a.go: [lost-comments] x → y"])

if __name__ == "__main__":
    unittest.main()
