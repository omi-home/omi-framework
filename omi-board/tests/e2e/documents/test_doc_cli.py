"""Doc commands through the real CLI (moved unchanged from test_documents.py's CLI tests)."""
import tempfile
import unittest

from helpers import make_plan_repo, make_root, run_cli, run_cli_json
from omi_board.documents.use_cases.show_docs import get_doc, list_docs
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board

SPEC = "docs/specs/shop.md"
PLAN = "docs/plans/p.md"
MODULE = "omi-board/scripts/omi_board/items.py"
MISSING = f"Task 1: omi-board/tests/test_c.py uses {MODULE}: add it to Files or mark it Unaffected"


class DocCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def approved_spec(self):
        self.write(SPEC, "# Shop\n\nold line\n")
        self.assertEqual(run_cli(self.root, "doc", "approve", SPEC, "--by", "alice")[0], 0)

    def p(self):
        return documents_ports(self.conn, self.root)

    def test_edit_after_approval_shows_changed_and_diff(self):
        # Catches: an edit after approval going unnoticed.
        self.approved_spec()
        self.conn.commit()
        self.write(SPEC, "# Shop\n\nnew line\n")
        self.assertEqual(run_cli(self.root, "doc", "sync")[0], 0)
        code, out, _ = run_cli(self.root, "doc", "list")
        self.assertRegex(out.splitlines()[0], r"^KIND\s+STATUS\s+CHANGED\s+REVIEW\s+VERSIONS\s+PATH\s+TITLE")
        self.assertRegex(out.splitlines()[1], r"spec\s+approved\s+yes\s+-\s+2\s+" + SPEC)
        diff = run_cli(self.root, "doc", "diff", SPEC)[1]
        self.assertIn("+new line", diff)
        self.assertIn("-old line", diff)
        out = run_cli(self.root, "doc", "show", SPEC, "--version", "1")[1]
        self.assertIn("old line", out)
        self.assertNotIn("new line", out)

    def test_missing_file_listed_missing(self):
        self.approved_spec()
        self.conn.commit()
        (self.root / SPEC).unlink()
        self.assertRegex(run_cli(self.root, "doc", "list")[1], r"approved\s+missing")

    def test_unknown_ref_exit_1(self):
        for args in (("show", "docs/specs/nope.md"), ("diff", "nope"), ("supersede", "a", "--by", "b")):
            code, _, err = run_cli(self.root, "doc", *args)
            self.assertEqual(code, 1)
            self.assertIn("omi-board: no document", err)

    def test_cli_approve_and_filters(self):
        self.write(SPEC, "# Shop\n")
        self.assertEqual(run_cli(self.root, "doc", "approve", SPEC, "--by", "bob")[0], 0)
        rows = run_cli_json(self.root, "doc", "list", "--status", "approved", "--kind", "spec")
        self.assertEqual([r["approved_by"] for r in rows], ["bob"])
        self.assertEqual(run_cli_json(self.root, "doc", "show", SPEC)["content"], "# Shop\n")

    def plan_missing(self, extra=""):
        return ("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                f"- Modify: `{MODULE}`\n"
                "- Test: `omi-board/tests/test_a.py`\n" + extra)

    def test_approve_plan_refused_on_missing_test(self):
        # Catches: a plan approved with a test missing from Files (the check only ran at import).
        make_plan_repo(self.root, PLAN, self.plan_missing())
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r")
        self.assertEqual(code, 1)
        self.assertIn(MISSING, err)
        self.assertNotIn("approved v", out)
        self.assertNotIn("approved", [d["status"] for d in list_docs(self.p()) if d["path"] == PLAN])

    def test_approve_plan_approved_when_test_in_files(self):
        make_plan_repo(self.root, PLAN, self.plan_missing().replace(
            "- Test: `omi-board/tests/test_a.py`", "- Test: `omi-board/tests/test_a.py`, `omi-board/tests/test_c.py`"))
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r", "--no-review", "test")
        self.assertEqual(code, 0, err)
        self.assertIn(f"{PLAN}: approved v1 by user", out)
        self.assertEqual(get_doc(self.p(), PLAN)["status"], "approved")

    def test_approve_plan_approved_when_unaffected(self):
        make_plan_repo(self.root, PLAN, self.plan_missing("- Unaffected: `omi-board/tests/test_c.py` (fixtures only)\n"))
        self.conn.commit()
        code, _, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r", "--no-review", "test")
        self.assertEqual(code, 0, err)
        self.assertEqual(get_doc(self.p(), PLAN)["status"], "approved")

    def plan_two_tasks(self):
        # Task 2's Modify file must exist in the fixture repo, else the new path check refuses the plan.
        self.write("r/omi-board/scripts/omi_board/quota.py", "")
        return ("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                f"- Modify: `{MODULE}`\n"
                "- Test: `omi-board/tests/test_a.py`\n"
                "- Test: `omi-board/tests/test_c.py`\n\n"
                "- [ ] Step 2: Run\n\n"
                "Run: `python3 -m pytest -q omi-board/tests`\nExpected: PASS.\n\n"
                "### Task 2: B\n\n**Files:**\n"
                "- Modify: `omi-board/scripts/omi_board/quota.py`\n"
                "- Test: `omi-board/tests/test_a.py`\n")

    def test_approve_plan_ignores_findings_of_done_task_and_warns(self):
        # Catches: editing a plan after its task is done refused by that task's own old Run step.
        make_plan_repo(self.root, PLAN, self.plan_two_tasks())
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-1', 1, 1, 'feature', 'P', '', 'p2', 'r', ?, 0, 'done')", (PLAN,))
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-2', 1, 2, 'task', 'A', '', 'p2', 'r', ?, 1, 'done')", (PLAN,))
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-3', 1, 3, 'task', 'B', '', 'p2', 'r', ?, 2, 'todo')", (PLAN,))
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r", "--no-review", "test")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), f"{PLAN}: approved v1 by user\nwarning: Task 1: Step 2 runs the whole folder omi-board/tests:"
                         " run only the task's test files (the gate runs the suites) (done task)")
        self.assertEqual(get_doc(self.p(), PLAN)["status"], "approved")

    def test_approve_plan_ignores_findings_of_cancelled_task_and_warns(self):
        # Catches: editing a plan after its task is cancelled refused by that task's own old Run step.
        make_plan_repo(self.root, PLAN, self.plan_two_tasks())
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-1', 1, 1, 'feature', 'P', '', 'p2', 'r', ?, 0, 'done')", (PLAN,))
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-2', 1, 2, 'task', 'A', '', 'p2', 'r', ?, 1, 'cancelled')", (PLAN,))
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-3', 1, 3, 'task', 'B', '', 'p2', 'r', ?, 2, 'todo')", (PLAN,))
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r", "--no-review", "test")
        self.assertEqual(code, 0, err)
        self.assertIn("warning: Task 1: Step 2 runs the whole folder omi-board/tests:"
                      " run only the task's test files (the gate runs the suites) (cancelled task)", out)
        self.assertEqual(get_doc(self.p(), PLAN)["status"], "approved")

    def test_approve_plan_refused_for_findings_of_todo_task(self):
        # Catches: a done-status filter that also lets an open task's folder step through.
        make_plan_repo(self.root, PLAN, self.plan_two_tasks())
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-1', 1, 1, 'feature', 'P', '', 'p2', 'r', ?, 0, 'done')", (PLAN,))
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-2', 1, 2, 'task', 'A', '', 'p2', 'r', ?, 1, 'todo')", (PLAN,))
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path, plan_task_number, status)"
                          " VALUES ('OMI-3', 1, 3, 'task', 'B', '', 'p2', 'r', ?, 2, 'todo')", (PLAN,))
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r")
        self.assertEqual(code, 1)
        self.assertIn("Task 1: Step 2 runs the whole folder omi-board/tests", err)
        self.assertNotIn("approved v", out)
        self.assertNotIn("approved", [d["status"] for d in list_docs(self.p()) if d["path"] == PLAN])

    def test_approve_plan_no_repo_known_warns_and_approves(self):
        make_plan_repo(self.root, PLAN, self.plan_missing())
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--no-review", "test")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), f"{PLAN}: approved v1 by user\nwarning: Files not checked: pass --repo <repo>")
        self.assertEqual(get_doc(self.p(), PLAN)["status"], "approved")

    def test_approve_plan_ignores_feature_repo_without_flag(self):
        # Catches: the feature item's repo silently running the check; only an explicit --repo does.
        make_plan_repo(self.root, PLAN, self.plan_missing())
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, priority, repo_path, plan_path, plan_task_number)"
                          " VALUES ('OMI-1', 1, 1, 'feature', 'P', 'p2', 'r', ?, 0)", (PLAN,))
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--no-review", "test")
        self.assertEqual(code, 0, err)
        self.assertIn("warning: Files not checked: pass --repo <repo>", out)
        self.assertEqual(get_doc(self.p(), PLAN)["status"], "approved")

    def test_approve_spec_as_today(self):
        self.write(SPEC, "# Shop\n")
        code, out, err = run_cli(self.root, "doc", "approve", SPEC)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), f"{SPEC}: approved v1 by user")
        self.assertNotIn("Files not checked", out)
        self.assertEqual(get_doc(self.p(), SPEC)["status"], "approved")

    def test_approve_design_file_refused(self):
        # Catches: approving a file inside a design folder approving the whole folder (exit 0).
        self.write("docs/design/feat/index.html", "<p>x</p>\n")
        code, _, err = run_cli(self.root, "doc", "approve", "docs/design/feat/index.html")
        self.assertEqual(code, 1)
        self.assertIn("docs/design/feat/index.html is not a docs/specs/*.md, docs/plans/*.md or docs/design/<feature> path", err)

    def test_approve_backslash_path_refused(self):
        # Catches: `docs\plans\a.md` being normalised to a real plan path and approved.
        code, _, err = run_cli(self.root, "doc", "approve", "docs\\plans\\a.md")
        self.assertEqual(code, 1)
        self.assertIn("is not a docs", err)

    def test_show_dot_part_refused_with_norm_message(self):
        # Catches: `doc show docs/../x.md` answering "no document ..." instead of the dot-part message.
        code, _, err = run_cli(self.root, "doc", "show", "docs/../x.md")
        self.assertEqual(code, 1)
        self.assertIn("docs/../x.md: a document path has no empty, '.' or '..' part", err)

    def test_diff_dot_part_says_no_document(self):
        # Catches: `doc diff ../x` printing norm's dot-part message (old _row did only rstrip("/")).
        code, _, err = run_cli(self.root, "doc", "diff", "../x")
        self.assertEqual(code, 1)
        self.assertIn("no document ../x", err)

    def test_approve_unknown_plan_path_refused(self):
        # Catches: --repo swallowing a bad path, or a bogus plan slipping past the check.
        code, _, err = run_cli(self.root, "doc", "approve", "docs/plans/none.md", "--repo", "r")
        self.assertEqual(code, 1)
        self.assertIn("no document", err)

    def test_doc_list_review_column_shows_skipped_reason(self):
        make_plan_repo(self.root, PLAN, self.plan_missing())
        self.conn.commit()
        code, _, err = run_cli(self.root, "doc", "approve", PLAN, "--no-review", "no quota")
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(self.root, "doc", "list", "--kind", "plan")
        self.assertEqual(code, 0, err)
        self.assertRegex(out.splitlines()[0], r"^KIND\s+STATUS\s+CHANGED\s+REVIEW\s+VERSIONS\s+PATH\s+TITLE")
        self.assertRegex(out.splitlines()[1], r"plan\s+approved\s+-\s+skipped \(no quota\)\s+1\s+" + PLAN)


if __name__ == "__main__":
    unittest.main()
