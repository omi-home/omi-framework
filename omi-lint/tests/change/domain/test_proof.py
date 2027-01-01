"""proof: `Proof:` lines of a report, parsed to (path, line, tests) or malformed."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain.proof import Proof, parse_proofs


class ParseProofs(unittest.TestCase):
    def test_python_path_in_head(self):
        # Catches: a node id `a/tests/test_b.py::Rules::test_quota` giving the file name as a test.
        self.assertEqual(
            parse_proofs("Proof: a/b.py:41 removed the check -> a/tests/test_b.py::Rules::test_quota failed\n"),
            ([Proof(report_line=1, path="a/b.py", lines=(41,), tests=("test_quota",),
                    spans=((41, 41),))], []))

    def test_two_tests_and_arrow_in_text(self):
        # Catches: the first ` -> ` taken, giving no test, or ` -> `if False:` ` eating the second.
        self.assertEqual(
            parse_proofs(
                "Proof: a/b.py:71 `if x:` -> `if False:` -> test_b.py::Rules::test_one "
                "and test_c.py::Other::test_two failed\n"),
            ([Proof(report_line=1, path="a/b.py", lines=(71,), tests=("test_one", "test_two"),
                    spans=((71, 71),))], []))

    def test_go_subtest_and_free_text_after_failed(self):
        # Catches: `TestScan/hai_nhánh` or the parenthetical `(test_x hung)` after `failed`
        # being taken as tests.
        self.assertEqual(
            parse_proofs(
                "Proof: s/mfa_repo_test.go:333 removed free() -> TestScan/hai_nhánh failed (test_x hung)\n"),
            ([Proof(report_line=1, path="s/mfa_repo_test.go", lines=(333,), tests=("TestScan",),
                    spans=((333, 333),))], []))

    def test_line_range_and_no_test_word(self):
        # Catches: a range read as one line, or free text `-> CI ... failed` inventing a test.
        self.assertEqual(
            parse_proofs("Proof: ci.yml:112-114 đổi phiên bản -> CI cài đúng bản đã ghim failed\n"),
            ([Proof(report_line=1, path="ci.yml", lines=(112, 114), tests=(),
                    spans=((112, 114),))], []))

    def test_one_line(self):
        # Catches: a single line read as anything but itself.
        proof = parse_proofs("Proof: a.go:7 removed -> TestLimit failed\n")[0][0]
        self.assertEqual(proof.lines, (7,))
        self.assertEqual(proof.spans, ((7, 7),))

    def test_several_lines_and_ranges(self):
        # Catches: `a.go:3,7-9` refused as malformed, or a later line or range end left out.
        self.assertEqual(
            parse_proofs("Proof: a.go:3,7-9 removed both guards -> TestLimit failed\n"),
            ([Proof(report_line=1, path="a.go", lines=(3, 7, 9), tests=("TestLimit",),
                    spans=((3, 3), (7, 9)))], []))
        proof = parse_proofs("Proof: `a.go:3,7` x -> TestLimit failed\n")[0][0]
        self.assertEqual(proof.lines, (3, 7))
        self.assertEqual(proof.spans, ((3, 3), (7, 7)))

    def test_task_class_and_test_class(self):
        # Catches: the class name `TaskGroups` / `TestOutput` being taken as a Go test.
        for text in ("Proof: x.py:3 y -> TaskGroups::test_finish failed\n",
                     "Proof: x.py:3 y -> TestOutput::test_finish failed\n"):
            with self.subTest(text=text):
                self.assertEqual(parse_proofs(text),
                                 ([Proof(report_line=1, path="x.py", lines=(3,), tests=("test_finish",),
                                         spans=((3, 3),))], []))

    def test_none_with_reason_skipped_bare_none_malformed(self):
        # Catches: `Proof: none` passing silently, or `none (<reason>)` counted malformed.
        self.assertEqual(parse_proofs("Proof: none (no new branch)\n"), ([], []))
        self.assertEqual(parse_proofs("Proof: none\n"), ([], [1]))
        self.assertEqual(parse_proofs("Proof: tests pass\n"), ([], [1]))

    def test_backticks_around_path_line_allowed(self):
        # Catches: a Proof line with backticks around the location refused as malformed.
        self.assertEqual(
            parse_proofs("Proof: `a/b.py:41` removed the check -> test_quota failed\n"),
            ([Proof(report_line=1, path="a/b.py", lines=(41,), tests=("test_quota",),
                    spans=((41, 41),))], []))

    def test_report_line_numbers_and_order(self):
        # Catches: a proof's report_line off by the lines before it, or malformed lines unordered.
        report = ("notes\n"
                  "Proof: none\n"
                  "Proof: a/b.py:41 removed the check -> test_quota failed\n"
                  "Proof: tests pass\n")
        proofs, malformed = parse_proofs(report)
        self.assertEqual(proofs, [Proof(report_line=3, path="a/b.py", lines=(41,), tests=("test_quota",),
                                        spans=((41, 41),))])
        self.assertEqual(malformed, [2, 4])

    def test_test_word_followed_by_dot_or_slash_excluded(self):
        # Catches: `test_one.py` (a file name) being read as a test name.
        self.assertEqual(
            parse_proofs("Proof: a/b.py:1 x -> test_one.py and test_two/three failed\n"),
            ([Proof(report_line=1, path="a/b.py", lines=(1,), tests=(), spans=((1, 1),))], []))

    def test_capital_test_preceded_by_slash_is_not_a_test(self):
        # Catches: `/TestFoo` (a path fragment) being taken as a Go test name.
        proofs, malformed = parse_proofs("Proof: a/b.py:1 x -> /TestFoo and TestBar failed\n")
        self.assertEqual(proofs[0].tests, ("TestBar",))
        self.assertEqual(proofs[0].spans, ((1, 1),))
        self.assertEqual(malformed, [])


class FreeTextProofs(unittest.TestCase):
    def test_a_script_path_has_no_test_names(self):
        # Catches: a vitest or node:test name holding `test_mode` refused as a test that does not exist.
        rest = "removed guard -> a.test.ts > keeps test_mode off failed"
        for ext in ("js", "jsx", "mjs", "cjs", "ts", "tsx", "mts", "cts", "vue"):
            with self.subTest(ext):
                self.assertEqual(parse_proofs(f"Proof: src/a.{ext}:3 {rest}\n"),
                                 ([Proof(report_line=1, path=f"src/a.{ext}", lines=(3,), tests=(),
                                         spans=((3, 3),))], []))
        self.assertEqual(parse_proofs(f"Proof: src/a.py:3 {rest}\n"),
                         ([Proof(report_line=1, path="src/a.py", lines=(3,), tests=("test_mode",),
                                 spans=((3, 3),))], []))


if __name__ == "__main__":
    unittest.main()
