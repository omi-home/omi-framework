"""omi-lint.py untested: a report on the change, never a refusal."""
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import helpers  # noqa: F401
from omi_lint.entry.main import main

FIX = "add a test that runs it, or tell the reviewer why none can"
PROBLEM = "no test runs lines 2-3"


def git(repo, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(repo), *args],
                   check=True, capture_output=True)


class Untested(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        repo = self.root / "shop"
        (repo / "web").mkdir(parents=True)
        source = repo / "web/a.ts"
        git(self.root, "init", "-q", "-b", "develop", "shop")
        source.write_text("one\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        git(repo, "update-ref", "refs/remotes/origin/develop", "HEAD")
        source.write_text("one\ntwo\nthree\n", encoding="utf-8")
        git(repo, "commit", "-q", "-a", "-m", "change")
        self.task = self.write("lint.json", json.dumps(
            {"repo": "shop", "base": "develop", "files": [], "auto_files": [], "allow": [], "excused": [],
             "test_commands": [], "report": "report.md"}))
        self.coverage = self.write("lcov.info", "SF:a.ts\nDA:1,1\nDA:2,0\nDA:3,0\nend_of_record\n")

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def run_untested(self, *extra, app="shop/web", task=None, coverage=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["untested", "--root", str(self.root), "--task", task or self.task, "--app", app,
                         "--coverage", coverage or self.coverage, *extra])
        return code, out.getvalue(), err.getvalue()

    def test_text_names_each_place_and_exits_0(self):
        # Catches: a finding turning the report into a refusal, or the count line lost.
        self.assertEqual(self.run_untested(), (
            0, f"web/a.ts:2: [untested-lines] {PROBLEM} → {FIX}\n"
               "omi-lint: 1 untested place(s) in the change (report only)\n", ""))

    def test_json(self):
        # Catches: the summary line breaking the JSON, or another key.
        code, out, err = self.run_untested("--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"untested": [
            {"rule": "untested-lines", "path": "web/a.ts", "line": 2, "problem": PROBLEM, "fix": FIX}]})

    def test_no_findings(self):
        # Catches: a clean change printing nothing, which reads as a crash.
        clean = self.write("clean.info", "SF:a.ts\nDA:2,1\nDA:3,1\n")
        self.assertEqual(self.run_untested(coverage=clean),
                         (0, "omi-lint: 0 untested place(s) in the change (report only)\n", ""))
        self.assertEqual(self.run_untested("--json", coverage=clean), (0, '{"untested": []}\n', ""))

    def test_app_is_the_repo_itself(self):
        # Catches: the repo's own path cut to something other than the empty app path.
        coverage = self.write("repo.info", "SF:web/a.ts\nDA:2,0\n")
        for app in ("shop", "./shop/"):
            with self.subTest(app=app):
                self.assertIn("web/a.ts:2: ", self.run_untested(app=app, coverage=coverage)[1])

    def test_app_with_a_backslash(self):
        # Catches: a path typed on Windows refused as outside the repo.
        self.assertIn("web/a.ts:2: ", self.run_untested(app="shop\\web")[1])

    def test_repo_is_the_workspace_itself(self):
        # Catches: repo `.` refusing every app as outside it.
        self.root = self.root / "shop"
        task = self.write("lint.json", Path(self.task).read_text(encoding="utf-8").replace('"shop"', '"."'))
        self.assertIn("web/a.ts:2: ", self.run_untested(app="web", task=task)[1])

    def test_app_outside_the_repo_exits_2(self):
        # Catches: a wrong --app reading as a clean change.
        for app in ("other", "shopping"):
            with self.subTest(app=app):
                code, out, err = self.run_untested(app=app)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(f"app {app} is not in the task's repo shop", err)

    def test_missing_or_unreadable_file_exits_2(self):
        # Catches: a missing report reading as "nothing is untested", or a traceback.
        binary = self.root / "binary"
        binary.write_bytes(b"\xff\xfe\x00")
        missing = str(self.root / "missing")
        for name, path in (("coverage", missing), ("coverage", str(binary)), ("task", missing), ("task", str(binary))):
            with self.subTest(name=name, path=path):
                code, out, err = self.run_untested(**{name: path})
                self.assertEqual((code, out), (2, ""))
                self.assertIn(f"omi-lint: cannot read {name} {path}: ", err)

    def test_unknown_coverage_file_exits_2(self):
        # Catches: an HTML report ending in a traceback or a clean result.
        page = self.write("coverage.html", "<html></html>\n")
        self.assertEqual(self.run_untested(coverage=page),
                         (2, "", "omi-lint: coverage: not a Go coverprofile or lcov file\n"))


if __name__ == "__main__":
    unittest.main()
