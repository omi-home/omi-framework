"""find_untested: the change's added lines that the coverage report counts as never run."""
import unittest
from unittest.mock import patch

import helpers  # noqa: F401
from fake_change_source import FakeChangeSource
from omi_lint.change.use_cases.find_untested import find_untested

FIX = "add a test that runs it, or tell the reviewer why none can"
GO_FILE = "services/identity/internal/a.go"
GO_MOD = {"services/identity/go.mod": "module example.com/shop // the shop\n\ngo 1.22\n"}


def added(path, start, count):
    """The -U0 diff of `count` lines added to `path` from line `start`."""
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -{start - 1},0 +{start},{count} @@\n" + "+x\n" * count)


def change(*parts, head_texts=None):
    return FakeChangeSource(changed=[p[0] for p in parts], diff="".join(added(*p) for p in parts),
                            head_texts=head_texts)


def rows(found):
    return [(v.path, v.line, v.problem) for v in found]


class GoCoverage(unittest.TestCase):
    def test_added_error_branch_no_test_runs(self):
        # Catches: the module path not mapped to the file's folder, or one violation per line.
        coverage = {"example.com/shop/internal/a.go": {11: 3, 12: 3, 13: 0, 14: 0, 15: 3}}
        found = find_untested("services/identity", coverage, change((GO_FILE, 12, 3), head_texts=GO_MOD))
        self.assertEqual(rows(found), [(GO_FILE, 13, "no test runs lines 13-14")])
        self.assertEqual((found[0].rule, found[0].fix), ("untested-lines", FIX))

    def test_covered_branch_gives_nothing(self):
        # Catches: every added line reported, whatever its count.
        coverage = {"example.com/shop/internal/a.go": {12: 3, 13: 1, 14: 1}}
        self.assertEqual(find_untested("services/identity", coverage,
                                       change((GO_FILE, 12, 3), head_texts=GO_MOD)), [])

    def test_old_untested_line_is_not_named(self):
        # Catches: untested code the branch did not add held against it.
        coverage = {"example.com/shop/internal/a.go": {12: 0, 40: 0, 41: 0}}
        found = find_untested("services/identity", coverage, change((GO_FILE, 12, 1), head_texts=GO_MOD))
        self.assertEqual(rows(found), [(GO_FILE, 12, "no test runs line 12")])

    def test_two_modules_with_the_same_file_name(self):
        # Catches: a file judged by the counts of another module's file of the same name.
        other = "services/orders/internal/a.go"
        texts = {**GO_MOD, "services/orders/go.mod": 'module "example.com/orders"\n'}
        source = change((GO_FILE, 5, 1), (other, 5, 1), head_texts=texts)
        both = {"example.com/shop/internal/a.go": {5: 1}, "example.com/orders/internal/a.go": {5: 0}}
        self.assertEqual(rows(find_untested("", both, source)), [(other, 5, "no test runs line 5")])
        self.assertEqual(find_untested("services/identity", {"example.com/orders/internal/a.go": {5: 0}}, source), [])

    def test_module_of_the_nearest_go_mod(self):
        # Catches: the repo's own go.mod missed, or taken for a file of a nested module.
        texts = {**GO_MOD, "go.mod": "module example.com/root\n"}
        coverage = {"example.com/root/cmd/a.go": {5: 0},
                    "example.com/root/services/identity/internal/a.go": {5: 0},
                    "example.com/shop/internal/a.go": {5: 1}}
        found = find_untested("", coverage, change(("cmd/a.go", 5, 1), (GO_FILE, 5, 1), head_texts=texts))
        self.assertEqual(rows(found), [("cmd/a.go", 5, "no test runs line 5")])

    def test_go_mod_without_a_module_line(self):
        # Catches: a crash on such a go.mod, or the search going on to the go.mod of another module above it.
        texts = {"go.mod": "module example.com/root\n", "services/identity/go.mod": "go 1.22\n"}
        coverage = {"internal/a.go": {5: 0}, "example.com/root/services/identity/internal/a.go": {5: 1}}
        found = find_untested("services/identity", coverage, change((GO_FILE, 5, 1), head_texts=texts))
        self.assertEqual(rows(found), [(GO_FILE, 5, "no test runs line 5")])

    def test_each_go_mod_is_read_once(self):
        # Catches: git started again for every parent folder of every changed file.
        source = change((GO_FILE, 5, 1), ("services/identity/internal/b.go", 5, 1), head_texts=GO_MOD)
        with patch.object(source, "head_text", wraps=source.head_text) as head_text:
            find_untested("services/identity", {}, source)
        self.assertEqual([c.args[0] for c in head_text.call_args_list],
                         ["services/identity/internal/go.mod", "services/identity/go.mod"])


class LcovCoverage(unittest.TestCase):
    def test_each_way_to_write_the_path(self):
        # Catches: a report path form that finds no file, so nothing is ever reported.
        source = change(("web/src/a.ts", 5, 1))
        for name in ("src/a.ts", "./src/a.ts", "src\\a.ts", "web/src/a.ts", "/home/ci/shop/web/src/a.ts",
                     "C:\\work\\shop\\web\\src\\a.ts"):
            with self.subTest(name=name):
                self.assertEqual(rows(find_untested("web", {name: {5: 0}}, source)),
                                 [("web/src/a.ts", 5, "no test runs line 5")])

    def test_another_files_path_is_not_taken(self):
        # Catches: a relative path matched by its end, or a match inside a folder name.
        source = change(("web/src/a.ts", 5, 1))
        for name in ("other/web/src/a.ts", "/ci/otherweb/src/a.ts"):
            with self.subTest(name=name):
                self.assertEqual(find_untested("web", {name: {5: 0}}, source), [])

    def test_shortest_absolute_path_wins(self):
        # Catches: src/a.ts of the repo judged by the counts of a package's src/a.ts.
        coverage = {"/ci/shop/packages/ui/src/a.ts": {5: 0}, "/ci/shop/src/a.ts": {5: 1}}
        self.assertEqual(find_untested("", coverage, change(("src/a.ts", 5, 1))), [])


class Lines(unittest.TestCase):
    def test_changed_test_file_is_not_named(self):
        # Catches: a helper in a test file reported as untested code.
        self.assertEqual(find_untested("web", {"src/a.test.ts": {5: 0}}, change(("web/src/a.test.ts", 5, 1))), [])

    def test_file_outside_the_app_is_not_named(self):
        # Catches: `web` also taking `website`, or a file of another app.
        coverage = {"website/a.ts": {5: 0}, "api/a.ts": {5: 0}}
        self.assertEqual(find_untested("web", coverage, change(("website/a.ts", 5, 1), ("api/a.ts", 5, 1))), [])

    def test_lines_apart_are_separate_places(self):
        # Catches: a line that ran, or one the report does not name, swallowed by a joined range.
        coverage = {"a.ts": {5: 0, 6: 0, 7: 2, 8: 0, 10: 0}}
        self.assertEqual(rows(find_untested("", coverage, change(("a.ts", 5, 6)))),
                         [("a.ts", 5, "no test runs lines 5-6"), ("a.ts", 8, "no test runs line 8"),
                          ("a.ts", 10, "no test runs line 10")])


class BuildTag(unittest.TestCase):
    TEST = "services/identity/internal/a_test.go"
    COVERAGE = {"example.com/shop/internal/a.go": {12: 0}}

    def run_with(self, test_text):
        source = change((GO_FILE, 12, 1), (self.TEST, 1, 1), head_texts={**GO_MOD, self.TEST: test_text})
        return rows(find_untested("services/identity", self.COVERAGE, source))

    def test_tagged_test_in_the_folder_changes_the_wording(self):
        # Catches: code called untested when its tests sit behind a tag the gate did not run.
        found = self.run_with("//go:build integration\n\npackage internal\n")
        self.assertEqual(found, [(GO_FILE, 12, 'no test the gate ran covers line 12; '
                                               'tests behind the build tag "integration" were not run')])

    def test_untagged_test_keeps_today_s_wording(self):
        # Catches: every changed test file taken for a tagged one, or a tag after `package` read.
        self.assertEqual(self.run_with("package internal\n\n//go:build x\n"),
                         [(GO_FILE, 12, "no test runs line 12")])

    def test_tagged_test_in_another_folder_keeps_today_s_wording(self):
        # Catches: a tag in a neighbouring folder changing the report of this folder.
        other = "services/identity/other/b_test.go"
        source = change((GO_FILE, 12, 1), (other, 1, 1),
                        head_texts={**GO_MOD, other: "//go:build integration\n\npackage other\n"})
        self.assertEqual(rows(find_untested("services/identity", self.COVERAGE, source)),
                         [(GO_FILE, 12, "no test runs line 12")])


if __name__ == "__main__":
    unittest.main()
