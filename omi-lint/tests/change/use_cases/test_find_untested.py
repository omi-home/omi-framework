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


class FolderChangeSource(FakeChangeSource):
    """A FakeChangeSource whose HEAD folder listing is its head_texts of direct files."""

    def folder(self, path):
        prefix = f"{path}/" if path else ""
        return sorted(p for p in self._head if p.startswith(prefix) and "/" not in p[len(prefix):])


def change(*parts, head_texts=None, deleted=()):
    return FolderChangeSource(changed=[p[0] for p in parts] + list(deleted),
                              diff="".join(added(*p) for p in parts), head_texts=head_texts)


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
    FOLDER = "services/identity/internal"
    TEST = "services/identity/internal/a_test.go"
    COVERAGE = {"example.com/shop/internal/a.go": {12: 0}}
    TAG = "//go:build integration\n\npackage internal\n"
    TAGGED = ('not measured: no test the gate ran covers line 12, and tests behind '
              'the build tag "integration" may not have run')
    PLAIN = "no test runs line 12"

    def run_with(self, test_text):
        source = change((GO_FILE, 12, 1), (self.TEST, 1, 1), head_texts={**GO_MOD, self.TEST: test_text})
        return rows(find_untested("services/identity", self.COVERAGE, source))

    def rows_for(self, target=GO_FILE, coverage=None, head_texts=(), parts=(), deleted=()):
        all_parts = [(target, 12, 1), *parts]
        source = change(*all_parts, head_texts={**GO_MOD, **dict(head_texts)}, deleted=deleted)
        return rows(find_untested("services/identity", coverage or self.COVERAGE, source))

    def test_tagged_test_in_the_folder_changes_the_wording(self):
        # Catches: code called untested when its tests sit behind a tag the gate did not run.
        self.assertEqual(self.run_with(self.TAG), [(GO_FILE, 12, self.TAGGED)])

    def test_untagged_test_keeps_today_s_wording(self):
        # Catches: every changed test file taken for a tagged one, or a tag after `package` read.
        self.assertEqual(self.run_with("package internal\n\n//go:build x\n"),
                         [(GO_FILE, 12, self.PLAIN)])

    def test_tagged_test_in_another_folder_keeps_today_s_wording(self):
        # Catches: a tag in a neighbouring folder changing the report of this folder.
        other = "services/identity/other/b_test.go"
        source = change((GO_FILE, 12, 1), (other, 1, 1),
                        head_texts={**GO_MOD, other: "//go:build integration\n\npackage other\n"})
        self.assertEqual(rows(find_untested("services/identity", self.COVERAGE, source)),
                         [(GO_FILE, 12, self.PLAIN)])

    def test_build_tag_comes_from_the_folder_at_head(self):
        # Catches: an untouched tagged test not named, a deleted test named, a tag after `package`
        # read, or a test in a subfolder judged by its parent's tag.
        db = f"{self.FOLDER}/db_test.go"
        a = f"{self.FOLDER}/a_test.go"
        e2e = ('not measured: no test the gate ran covers line 12, and tests behind '
               'the build tag "e2e" may not have run')
        cases = [
            ("tagged test not in the change", {db: self.TAG}, (), (), self.TAGGED),
            ("tagged test in the change", {db: self.TAG}, ((db, 1, 1),), (), self.TAGGED),
            ("tagged test deleted by the change", {}, (), (db,), self.PLAIN),
            ("only an untagged test", {db: "package internal\n"}, (), (), self.PLAIN),
            ("untagged and tagged tests", {a: "package internal\n", db: self.TAG}, (), (), self.TAGGED),
            ("two tagged tests, first by name", {db: self.TAG, a: "//go:build e2e\n\npackage internal\n"},
             (), (), e2e),
            ("tagged test in a subfolder", {f"{self.FOLDER}/sub/db_test.go": self.TAG}, (), (), self.PLAIN),
            ("tag after package", {db: "package internal\n\n//go:build integration\n"}, (), (), self.PLAIN),
        ]
        for name, head_texts, parts, deleted, want in cases:
            with self.subTest(name=name):
                self.assertEqual(self.rows_for(head_texts=head_texts, parts=parts, deleted=deleted),
                                 [(GO_FILE, 12, want)])

    def test_python_file_beside_a_tagged_go_test(self):
        # Catches: the tag of a neighbouring Go test changing the wording for another language.
        target = f"{self.FOLDER}/a.py"
        self.assertEqual(self.rows_for(target, {target: {12: 0}}, {f"{self.FOLDER}/db_test.go": self.TAG}),
                         [(target, 12, self.PLAIN)])

    def test_folder_and_head_text_are_each_read_once(self):
        # Catches: git started again for another Go file of the same folder or another read of a test.
        a = f"{self.FOLDER}/a.go"
        b = f"{self.FOLDER}/b.go"
        t1 = f"{self.FOLDER}/a_test.go"
        t2 = f"{self.FOLDER}/b_test.go"
        source = change((a, 12, 1), (b, 12, 1),
                        head_texts={**GO_MOD, t1: "package internal\n", t2: "package internal\n"})
        coverage = {**self.COVERAGE, "example.com/shop/internal/b.go": {12: 0}}
        with patch.object(source, "folder", wraps=source.folder) as folder, \
             patch.object(source, "head_text", wraps=source.head_text) as head_text:
            rows(find_untested("services/identity", coverage, source))
        self.assertEqual([c.args[0] for c in folder.call_args_list], [self.FOLDER])
        self.assertEqual([c.args[0] for c in head_text.call_args_list],
                         [f"{self.FOLDER}/go.mod", "services/identity/go.mod", t1, t2])

    def test_folder_is_not_read_when_no_line_is_untested(self):
        # Catches: git started for a folder whose Go file has no untested added line.
        source = change((GO_FILE, 12, 1), head_texts={**GO_MOD, self.TEST: self.TAG})
        with patch.object(source, "folder", wraps=source.folder) as folder:
            self.assertEqual(find_untested("services/identity", {"example.com/shop/internal/a.go": {12: 1}},
                                           source), [])
        self.assertEqual(folder.call_args_list, [])



if __name__ == "__main__":
    unittest.main()
