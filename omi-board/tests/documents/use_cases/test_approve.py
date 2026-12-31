"""approve use case (moved from test_documents.py's direct approve cases)."""
import tempfile
import unittest
from dataclasses import replace

from helpers import make_root
from omi_board.documents.use_cases.approve import approve
from omi_board.documents.use_cases.show_docs import get_doc
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"
PLAN = "docs/plans/p.md"


class _FakePlans:
    def __init__(self, findings): self._findings = findings
    def files_check(self, plan, repo): return list(self._findings)


class Approve(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)
        self.p = documents_ports(self.conn, self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_approve_syncs_and_sets_state(self):
        self.write(SPEC, "# Shop\n\nold line\n")
        approve(self.p, SPEC, by="alice")
        doc = get_doc(self.p, SPEC)
        self.assertEqual((doc["status"], doc["approved_number"], doc["approved_by"]), ("approved", 1, "alice"))
        self.assertTrue(doc["approved_at"])

    def test_approve_unknown_path_refused(self):
        with self.assertRaises(BoardError):
            approve(self.p, "docs/specs/none.md")

    def test_approve_plan_open_task_finding_refuses(self):
        # Catches: a plan approved while an open task has a files-check finding.
        self.write("docs/plans/p.md", "# P\n\n### Task 1: A\n\n**Files:**\n- Modify: `m.py`\n")
        self.p = replace(self.p, plans=_FakePlans([{"task": 1, "test": "tests/test_c.py", "module": "m.py",
                                                     "line": "Task 1: tests/test_c.py uses m.py: add it"}]))
        with self.assertRaises(BoardError) as caught:
            approve(self.p, "docs/plans/p.md", by="bob", repo="r")
        self.assertIn("Task 1: tests/test_c.py uses m.py", str(caught.exception))
        with self.assertRaises(BoardError):
            get_doc(self.p, "docs/plans/p.md")   # refused before sync/approve: nothing recorded yet

    def test_approve_plan_closed_task_finding_warns(self):
        # Catches: a closed task's stale finding refusing a plan approval instead of warning.
        self.write("docs/plans/p.md", "# P\n\n### Task 1: A\n\n**Files:**\n- Modify: `m.py`\n")
        self.conn.execute(
            "INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path,"
            " plan_task_number, status) VALUES ('OMI-1', 1, 1, 'feature', 'P', '', 'p2', 'r', ?, 0, 'done')",
            ("docs/plans/p.md",))
        self.conn.execute(
            "INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path,"
            " plan_task_number, status) VALUES ('OMI-2', 1, 2, 'task', 'A', '', 'p2', 'r', ?, 1, 'cancelled')",
            ("docs/plans/p.md",))
        self.conn.commit()
        self.p = replace(self.p, plans=_FakePlans([{"task": 1, "test": "tests/test_c.py", "module": "m.py",
                                                     "line": "Task 1: tests/test_c.py uses m.py: add it"}]))
        data = approve(self.p, "docs/plans/p.md", by="bob", repo="r")
        self.assertEqual(data["status"], "approved")
        self.assertEqual(data["warnings"], ["Task 1: tests/test_c.py uses m.py: add it to Files or mark it Unaffected (cancelled task)"])

    def test_approve_plan_closed_tasks_from_port(self):
        # Catches: closed_tasks(plan_path) missing done/cancelled or leaking other plans.
        self.conn.execute(
            "INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path,"
            " plan_task_number, status) VALUES ('OMI-1', 1, 1, 'feature', 'P', '', 'p2', 'r', ?, 0, 'done')",
            ("docs/plans/p.md",))
        self.conn.execute(
            "INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path,"
            " plan_task_number, status) VALUES ('OMI-2', 1, 2, 'task', 'A', '', 'p2', 'r', ?, 1, 'done')",
            ("docs/plans/p.md",))
        self.conn.execute(
            "INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path,"
            " plan_task_number, status) VALUES ('OMI-3', 1, 3, 'task', 'B', '', 'p2', 'r', ?, 2, 'todo')",
            ("docs/plans/p.md",))
        self.conn.execute(
            "INSERT INTO items(key, project_id, number, kind, title, body, priority, repo_path, plan_path,"
            " plan_task_number, status) VALUES ('OMI-4', 1, 4, 'task', 'C', '', 'p2', 'r', ?, 3, 'cancelled')",
            ("docs/plans/q.md",))
        self.conn.commit()
        self.assertEqual(self.p.items.closed_tasks("docs/plans/p.md"), {0: "done", 1: "done"})

    def test_plan_with_a_path_error_is_not_approved(self):
        # Catches: a plan whose Modify path does not exist approving clean.
        self.write("docs/plans/p.md", "# P\n\n### Task 1: A\n\n**Files:**\n- Modify: `nope.py`\n")
        self.p = replace(self.p, plans=_FakePlans([{"task": 1, "kind": "path", "path": "nope.py",
                                                      "line": "Task 1: nope.py is not a file in the repo"}]))
        with self.assertRaises(BoardError) as caught:
            approve(self.p, "docs/plans/p.md", by="bob", repo="r")
        self.assertIn("nope.py is not a file", str(caught.exception))
        with self.assertRaises(BoardError):
            get_doc(self.p, "docs/plans/p.md")

    def test_no_review_refuses_a_spec(self):
        self.write(SPEC, "# Shop\n")
        with self.assertRaisesRegex(BoardError, "^--no-review is only for plans$"):
            approve(self.p, SPEC, no_review="no quota")
        with self.assertRaises(BoardError):
            get_doc(self.p, SPEC)

    def test_no_review_refuses_a_design(self):
        self.write("docs/design/feat/a.html", "<p>x</p>\n")
        with self.assertRaisesRegex(BoardError, "^--no-review is only for plans$"):
            approve(self.p, "docs/design/feat", no_review="no quota")
        with self.assertRaises(BoardError):
            get_doc(self.p, "docs/design/feat")

    def test_no_review_needs_a_reason(self):
        self.write("docs/plans/p.md", "# P\n")
        for reason in ("", "   "):
            with self.assertRaisesRegex(BoardError, "^--no-review needs a reason$"):
                approve(self.p, "docs/plans/p.md", no_review=reason)
        with self.assertRaises(BoardError):
            get_doc(self.p, "docs/plans/p.md")

    def test_no_review_records_a_skipped_review_of_the_approved_version(self):
        self.write("docs/plans/p.md", "# P\n\nold line\n")
        self.p.syncer.sync(["docs/plans/p.md"])
        self.write("docs/plans/p.md", "# P\n\nnew line\n")
        data = approve(self.p, "docs/plans/p.md", no_review="no quota")
        doc_id = self.p.documents.require(PLAN)["id"]
        review = self.p.reviews.latest(doc_id)
        self.assertEqual((review["round"], review["kind"], review["reason"], review["version"], review["findings"]),
                         (1, "skipped", "no quota", data["approved_number"], []))
        self.assertEqual(data["approved_number"], 2)


if __name__ == "__main__":
    unittest.main()
