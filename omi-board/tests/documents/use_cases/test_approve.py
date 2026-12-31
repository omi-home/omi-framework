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
PLAN_TEXT = """# Shop Implementation Plan

**Spec:** `docs/specs/shop.md`

**Goal:** Sell things.

## Global Constraints

- stdlib only.

### Task 1: First

**Files:**
- Create: `a.py`

**Depends:** none · **Risk:** low · **Level:** low

**Interfaces:**
- `a()` in `a.py`

- [ ] **Step 1: Write a**

### Task 2: Second

**Files:**
- Modify: `b.py`

**Depends:** Task 1 · **Risk:** low · **Level:** low

**Interfaces:**
- `b()` in `b.py`

- [ ] **Step 1: Do b**

## Acceptance criteria

- Everything works.
"""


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
        data = approve(self.p, "docs/plans/p.md", by="bob", repo="r", no_review="test")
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

    def reviewed_plan(self, text=PLAN_TEXT, findings=(), *, kind="reviewed", approve=False):
        self.write(PLAN, text)
        self.p.syncer.sync([PLAN])
        doc_id = self.p.documents.require(PLAN)["id"]
        version_id = self.p.documents.latest_version(doc_id)
        if approve:
            self.p.documents.set_approved(doc_id, version_id, "user")
        if kind or findings:
            self.p.reviews.add(doc_id, version_id, 1, kind, None, list(findings))
        return doc_id

    def test_plan_without_review_is_refused(self):
        self.write(PLAN, PLAN_TEXT)
        for repo, name in (("r", "r"), (None, "<repo>")):
            with self.assertRaises(BoardError) as caught:
                approve(self.p, PLAN, repo=repo)
            self.assertEqual(str(caught.exception),
                             f"{PLAN} was never reviewed: run omi_squad.py review-draft {PLAN} --repo {name}")
        with self.assertRaises(BoardError):
            get_doc(self.p, PLAN)

    def test_plan_with_unanswered_findings_is_refused(self):
        findings = [{"severity": "risk", "line_start": 30, "task_number": 1, "text": "one"},
                    {"severity": "bug", "line_start": 43, "task_number": 2, "text": "two"}]
        self.reviewed_plan(findings=findings)
        with self.assertRaises(BoardError) as caught:
            approve(self.p, PLAN, repo="r")
        self.assertEqual(str(caught.exception),
                         f"{PLAN} has 2 review finding(s) without an answer: "
                         f"run omi_squad.py review-draft {PLAN} --repo r --answers <file>")
        self.p.reviews.answer(self.p.reviews.latest(self.p.documents.require(PLAN)["id"])["id"], 1, "fixed")
        with self.assertRaises(BoardError) as caught:
            approve(self.p, PLAN)
        self.assertEqual(str(caught.exception),
                         f"{PLAN} has 1 review finding(s) without an answer: "
                         f"run omi_squad.py review-draft {PLAN} --repo <repo> --answers <file>")

    def test_plan_with_answered_first_round_waits_for_second_review(self):
        findings = [{"severity": "risk", "line_start": 30, "task_number": 1, "text": "one"}]
        self.reviewed_plan(findings=findings)
        self.p.reviews.answer(self.p.reviews.latest(self.p.documents.require(PLAN)["id"])["id"], 1, "fixed")
        with self.assertRaises(BoardError) as caught:
            approve(self.p, PLAN, repo="r")
        self.assertEqual(str(caught.exception),
                         f"{PLAN} waits for its second review: run omi_squad.py review-draft {PLAN} --repo r")

    def test_plan_changed_since_review_is_refused(self):
        self.reviewed_plan()
        changed = (PLAN_TEXT.replace("**Goal:** Sell things.", "**Goal:** Sell more things.")
                   .replace("- `a()` in `a.py`", "- `a(x)` in `a.py`")
                   .replace("- stdlib only.", "- stdlib only, fast.")
                   + "\n### Task 9: Ninth\n\n**Files:**\n- Create: `n.py`\n\n"
                   "**Depends:** Task 2 · **Risk:** low · **Level:** low\n\n"
                   "**Interfaces:**\n- `n()` in `n.py`\n\n- [ ] **Step 1: Do n**\n")
        self.write(PLAN, changed)
        with self.assertRaises(BoardError) as caught:
            approve(self.p, PLAN, repo="r")
        self.assertEqual(str(caught.exception),
                         f"{PLAN} changed since its review (Task 1, new Task 9, Global Constraints): "
                         f"run omi_squad.py review-draft {PLAN} --repo r")
        with self.assertRaises(BoardError) as caught:
            approve(self.p, PLAN)
        self.assertIn("--repo <repo>", str(caught.exception))
        self.assertEqual(self.p.documents.require(PLAN)["approved_version_id"], None)
        self.assertEqual(self.p.documents.latest_version(self.p.documents.require(PLAN)["id"]), 1)

    def test_clean_review_then_a_path_added_to_files_is_approved(self):
        doc_id = self.reviewed_plan()
        self.write(PLAN, PLAN_TEXT.replace("- Create: `a.py`", "- Create: `a.py`\n- Test: `tests/test_a.py`"))
        data = approve(self.p, PLAN, repo="r")
        self.assertEqual(data["status"], "approved")
        self.assertEqual(data["approved_number"], 2)
        self.assertEqual(self.p.reviews.latest(doc_id)["version"], 1)

    def test_unreadable_compared_text_refuses_with_cannot_be_compared(self):
        unreadable = PLAN_TEXT.replace("- Create: `a.py`", "- Changed: a.py")
        self.reviewed_plan(text=unreadable, kind=None, approve=True)
        self.write(PLAN, PLAN_TEXT)
        want = (f"{PLAN} changed since its review, and the earlier text cannot be compared: "
                f"run omi_squad.py review-draft {PLAN} --repo ")
        for repo, name in (("r", "r"), (None, "<repo>")):
            with self.assertRaises(BoardError) as caught:
                approve(self.p, PLAN, repo=repo)
            self.assertEqual(str(caught.exception), want + name)
        doc_id = self.p.documents.require(PLAN)["id"]
        self.assertEqual(self.p.documents.require(PLAN)["approved_version_id"],
                         self.p.documents.version_id(doc_id, 1))
        self.assertEqual(self.p.documents.latest_version(doc_id), 1)

    def test_legacy_approved_plan_with_unreadable_unchanged_text_is_approved(self):
        unreadable = PLAN_TEXT.replace("- Create: `a.py`", "- Changed: a.py")
        self.reviewed_plan(text=unreadable, kind=None, approve=True)
        data = approve(self.p, PLAN)
        self.assertEqual(data["status"], "approved")
        self.assertEqual(data["approved_number"], 1)

    def test_legacy_approved_plan_allows_a_path_and_refuses_a_task(self):
        doc_id = self.reviewed_plan(kind=None, approve=True)
        paths_added = PLAN_TEXT.replace("- Create: `a.py`", "- Create: `a.py`\n- Test: `tests/test_a.py`")
        self.write(PLAN, paths_added)
        data = approve(self.p, PLAN, repo="r")
        self.assertEqual(data["status"], "approved")
        self.assertEqual(data["approved_number"], 2)
        self.write(PLAN, paths_added + "\n### Task 9: Ninth\n\n**Files:**\n- Create: `n.py`\n\n"
                   "**Depends:** Task 2 · **Risk:** low · **Level:** low\n\n"
                   "**Interfaces:**\n- `n()` in `n.py`\n\n- [ ] **Step 1: Do n**\n")
        with self.assertRaises(BoardError) as caught:
            approve(self.p, PLAN, repo="r")
        self.assertEqual(str(caught.exception),
                         f"{PLAN} changed since its review (new Task 9): "
                         f"run omi_squad.py review-draft {PLAN} --repo r")
        self.assertEqual(self.p.documents.require(PLAN)["approved_version_id"],
                         self.p.documents.version_id(doc_id, 2))
        self.assertEqual(self.p.documents.latest_version(doc_id), 2)


if __name__ == "__main__":
    unittest.main()
