"""field-feedback add: a report from a project, sanitized and deduped onto this board."""
import io
import json
import sys
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json

from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.shared.adapters.sqlite.connection import open_readonly

TITLE = "omi-squad: gate ignores verify paths"
BODY = ("## What happened\n\nThe gate ignored the verify paths.\n\n## Expected\n\nIt runs them.\n\n"
        "## Framework\n\nomi-squad 0.13.0, `omi_squad.py run`\n\n## Reproduce\n\n1. Run a task.\n")


class FieldFeedback(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.body = self.root / "report.md"
        self.body.write_text(BODY, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def reports(self):
        conn = open_readonly(self.root)
        try:
            return SqliteReports(conn).list()
        finally:
            conn.close()

    def add(self, *extra, body_file=None, kind="bug", title=TITLE):
        return run_cli(self.root, "field-feedback", "add", "--kind", kind, "--title", title,
                       "--body-file", body_file or str(self.body), *extra)

    def test_body_file_then_the_same_report_again(self):
        self.assertEqual(self.add("--project", "minibox"), (0, "FB-1 (new)\n", ""))
        self.assertEqual(self.add("--blocked"), (0, "+1 to FB-1\n", ""))
        reports = self.reports()
        self.assertEqual(len(reports), 1)
        self.assertEqual((reports[0]["key"], reports[0]["blocked"], reports[0]["status"]),
                         ("FB-1", True, "new"))
        self.assertIn("- ", reports[0]["body"])
        self.assertIn("minibox", reports[0]["body"])
        self.assertEqual(run_cli_json(self.root, "list"), [])

    def test_body_from_stdin_and_json(self):
        stdin = sys.stdin
        sys.stdin = io.StringIO(BODY.replace("It runs them.", "It runs them; minibox is fine."))
        try:
            code, out, err = self.add("--json", "--redact", "minibox", body_file="-")
        finally:
            sys.stdin = stdin
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"key": "FB-1", "new": True, "occurrences": 1})
        body = self.reports()[0]["body"]
        self.assertIn("[redacted] is fine", body)
        self.assertIn("a project", body)

    def test_run_paths_with_the_key_removed_survive(self):
        paths = [f"/runs/<KEY>/f{n}.md" for n in range(6)]
        self.body.write_text(BODY.replace("It runs them.", "It reads " + ", ".join(paths) + "."), encoding="utf-8")
        self.assertEqual(self.add(), (0, "FB-1 (new)\n", ""))
        body = self.reports()[0]["body"]
        for path in paths:
            self.assertIn(path, body)

    def test_an_idea_with_one_line_of_text(self):
        self.body.write_text("One line of text.\n", encoding="utf-8")
        self.assertEqual(self.add("--kind", "idea", "--title", "omi-board: a feedback page"),
                         (0, "FB-1 (new)\n", ""))
        report = self.reports()[0]
        self.assertEqual((report["kind"], report["plugin"], report["title"]),
                         ("idea", "omi-board", "a feedback page"))
        self.assertEqual(run_cli_json(self.root, "list"), [])

    def test_an_empty_idea_exits_1_and_files_nothing(self):
        self.body.write_text("  \n", encoding="utf-8")
        code, out, err = self.add("--kind", "idea", "--title", "omi-board: a feedback page")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "omi-board: field-feedback: the body is empty\n")
        self.assertEqual(self.reports(), [])

    def test_a_refusal_exits_1_and_files_nothing(self):
        self.body.write_text(BODY.replace("It runs them.", "```\n" + "x\n" * 10 + "```"), encoding="utf-8")
        code, out, err = self.add()
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "omi-board: field-feedback: too much project detail; rewrite in framework terms\n")
        self.assertEqual(run_cli_json(self.root, "list"), [])
        self.assertEqual(self.reports(), [])


if __name__ == "__main__":
    unittest.main()
