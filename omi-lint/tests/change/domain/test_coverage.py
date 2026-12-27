"""parse_coverage and added_lines: a coverage report and a -U0 diff as line numbers."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain.coverage import added_lines, parse_coverage
from omi_lint.shared.domain.config import ConfigError

UNKNOWN = "coverage: not a Go coverprofile or lcov file"


class ParseCoverage(unittest.TestCase):
    def assert_unknown(self, text):
        with self.assertRaises(ConfigError) as caught:
            parse_coverage(text)
        self.assertEqual(str(caught.exception), UNKNOWN)

    def test_go_block_counts_both_its_lines(self):
        # Catches: the first or last line of a block left out, or a blank line between blocks refused.
        text = "mode: set\nexample.com/shop/a.go:3.10,5.2 2 0\n\nexample.com/shop/a.go:8.1,8.9 1 1\n"
        self.assertEqual(parse_coverage(text), {"example.com/shop/a.go": {3: 0, 4: 0, 5: 0, 8: 1}})

    def test_go_line_in_two_blocks_takes_the_higher_count(self):
        # Catches: the last (or the first) block of a line winning, in either order.
        for blocks in (["1.1,3.9 1 4", "3.9,5.2 1 0"], ["3.9,5.2 1 0", "1.1,3.9 1 4"]):
            with self.subTest(blocks=blocks):
                text = "mode: count\n" + "".join(f"m/a.go:{b}\n" for b in blocks)
                self.assertEqual(parse_coverage(text), {"m/a.go": {1: 4, 2: 4, 3: 4, 4: 0, 5: 0}})

    def test_go_path_with_a_space(self):
        # Catches: splitting the line at its first space.
        text = "mode: atomic\nexample.com/shop/my app/a.go:1.1,1.9 1 7\n"
        self.assertEqual(parse_coverage(text), {"example.com/shop/my app/a.go": {1: 7}})

    def test_go_profile_without_blocks(self):
        # Catches: a package without statements refused as an unknown file.
        self.assertEqual(parse_coverage("mode: set\n"), {})

    def test_lcov(self):
        # Catches: other records read as lines, a checksum refused, a file's second record replacing the first.
        text = ("TN:\nSF:src/a.ts\nFN:1,go\nFNDA:0,go\nDA:1,0\nDA:2,3,abc=\nBRDA:1,0,0,-\nLF:2\nend_of_record\n"
                "SF:C:\\w\\b.ts\r\nDA:4,0\r\nend_of_record\nSF:src/a.ts\nDA:1,2\nDA:2,0\nend_of_record\n")
        self.assertEqual(parse_coverage(text), {"src/a.ts": {1: 2, 2: 3}, "C:\\w\\b.ts": {4: 0}})

    def test_empty_text_is_unknown(self):
        # Catches: an empty report reading as "nothing is untested".
        self.assert_unknown("")

    def test_html_page_is_unknown(self):
        # Catches: the HTML report named by mistake reading as a clean result.
        self.assert_unknown("<!DOCTYPE html>\n<html><body>mode: set</body></html>\n")

    def test_broken_go_line_is_unknown(self):
        # Catches: a cut-off profile judged as if it were whole.
        self.assert_unknown("mode: set\nm/a.go:1.1,2.")

    def test_broken_lcov_line_is_unknown(self):
        # Catches: a DA line without a count, or before any SF line, skipped or crashing.
        self.assert_unknown("SF:a.ts\nDA:1\n")
        self.assert_unknown("DA:1,0\nSF:a.ts\n")


class AddedLines(unittest.TestCase):
    def test_lines_per_file(self):
        # Catches: a hunk without a count, a pure deletion or a deleted file read wrongly.
        diff = ("diff --git a/a.go b/a.go\n--- a/a.go\n+++ b/a.go\n"
                "@@ -1 +1 @@ package a\n-x\n+y\n@@ -5,2 +4,0 @@\n-x\n-x\n@@ -9,0 +7,3 @@\n+x\n+x\n+x\n"
                "diff --git a/b.go b/b.go\n--- a/b.go\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-x\n-x\n"
                "diff --git a/my app/c.go b/my app/c.go\n--- /dev/null\n+++ b/my app/c.go\t\n@@ -0,0 +1,2 @@\n+x\n+x\n")
        self.assertEqual(added_lines(diff), {"a.go": [1, 7, 8, 9], "my app/c.go": [1, 2]})

    def test_added_text_that_looks_like_a_header(self):
        # Catches: an added line `++ b/other` (`+++ b/other` in the diff) taken for the next file's name.
        diff = ("diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n"
                "@@ -0,0 +1 @@\n+++ b/other\n@@ -3,0 +5 @@\n+x\n")
        self.assertEqual(added_lines(diff), {"a.txt": [1, 5]})


if __name__ == "__main__":
    unittest.main()
