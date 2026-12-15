"""omi_board.documents: snapshot spec/plan/design files into documents + versions, only when the sha256 changes."""
import tempfile
import unittest

from helpers import make_plan_repo, make_root, run_cli, run_cli_json
from omi_board import documents
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"
PLAN = "docs/plans/p.md"
MODULE = "omi-board/scripts/omi_board/items.py"
MISSING = f"Task 1: omi-board/tests/test_c.py uses {MODULE}: add it to Files or mark it Unaffected"


class Documents(unittest.TestCase):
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

    def versions(self, rel):
        return self.conn.execute("SELECT count(*) FROM document_versions v JOIN documents d ON d.id=v.document_id "
                                 "WHERE d.path=?", (rel,)).fetchone()[0]

    def test_new_spec_is_draft_v1(self):
        self.write(SPEC, "intro\n# Shop\n\nbody\n")
        self.assertEqual(documents.sync(self.conn, self.root), {"added": [SPEC], "versioned": [], "missing": []})
        doc = documents.get_doc(self.conn, SPEC)
        self.assertEqual((doc["kind"], doc["title"], doc["status"], doc["latest"]), ("spec", "Shop", "draft", 1))
        self.assertEqual(doc["content"], "intro\n# Shop\n\nbody\n")
        self.assertEqual((doc["approved_number"], doc["changed_since_approval"], doc["missing"]), (None, False, False))
        self.assertEqual(documents.get_doc(self.conn, str(doc["id"]))["path"], SPEC)

    def test_crlf_and_cr_stored_as_lf_with_same_sha(self):
        # Catches: Windows text-mode CRLF changing content and sha256 of the same file.
        for rel, lf in ((SPEC, b"# Shop\nbody\n"), ("docs/design/f/a.html", b"<p>hi</p>\n")):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            target = rel.rsplit("/", 1)[0] if "design" in rel else rel
            path.write_bytes(lf.replace(b"\n", b"\r\n"))
            crlf = documents.snapshot(self.root, target)
            path.write_bytes(lf)
            self.assertNotIn("\r", crlf[2])
            self.assertEqual(crlf, documents.snapshot(self.root, target))
        path = self.root / SPEC
        path.write_bytes(b"# Shop\rbody\r")
        self.assertEqual(documents.snapshot(self.root, SPEC)[2], "# Shop\nbody\n")
        path.write_bytes(b"# Shop\r\nbody\r\n")
        documents.sync(self.conn, self.root, [SPEC])
        path.write_bytes(b"# Shop\nbody\n")
        self.assertEqual(documents.sync(self.conn, self.root, [SPEC])["versioned"], [])

    def test_same_content_adds_no_version_and_edit_adds_v2(self):
        # Catches: storing an identical snapshot on every sync (board bloat).
        self.write(SPEC, "# Shop\n")
        documents.sync(self.conn, self.root)
        self.assertEqual(documents.sync(self.conn, self.root), {"added": [], "versioned": [], "missing": []})
        self.assertEqual(self.versions(SPEC), 1)
        self.write(SPEC, "# Shop\n\nmore\n")
        self.assertEqual(documents.sync(self.conn, self.root, [SPEC])["versioned"], [SPEC])
        self.assertEqual((self.versions(SPEC), documents.get_doc(self.conn, SPEC)["latest"]), (2, 2))

    def test_history_is_append_only_and_revert_is_unchanged(self):
        # Catches: an undone edit rewriting history, or still flagged as changed since approval.
        rel = "docs/design/orders"
        self.write(f"{rel}/a.html", "A\n"); self.write(f"{rel}/approved", "")
        documents.sync(self.conn, self.root)                                   # v1 approved (legacy)
        self.write(f"{rel}/a.html", "B\n"); documents.sync(self.conn, self.root)
        self.assertTrue(documents.get_doc(self.conn, rel)["changed_since_approval"])
        self.write(f"{rel}/a.html", "A\n")
        self.assertEqual(documents.sync(self.conn, self.root)["versioned"], [rel])
        doc = documents.get_doc(self.conn, rel)
        self.assertEqual((doc["latest"], doc["approved_number"], doc["changed_since_approval"]), (3, 1, False))
        rows = self.conn.execute("SELECT number, sha256 FROM document_versions WHERE document_id=? ORDER BY number",
                                 (doc["id"],)).fetchall()
        self.assertEqual([r[0] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0][1], rows[2][1])

    def test_plan_title_drops_plan_suffix(self):
        self.write("docs/plans/a.md", "# Shop Implementation Plan\n")
        self.write("docs/plans/b.md", "# Cart Plan\n")
        documents.sync(self.conn, self.root)
        titles = {d["path"]: (d["kind"], d["title"]) for d in documents.list_docs(self.conn, kind="plan")}
        self.assertEqual(titles, {"docs/plans/a.md": ("plan", "Shop"), "docs/plans/b.md": ("plan", "Cart")})

    def test_design_folder_with_image_and_legacy_approved(self):
        # Catches: an image read as text (or failing sync), and the old `approved` marker lost on migration.
        rel = "docs/design/orders"
        self.write(f"{rel}/a.html", "<p>hi</p>\n")
        (self.root / rel / "b.png").write_bytes(b"\x89PNG\x00\xff")
        self.write(f"{rel}/approved", "")
        self.assertEqual(documents.sync(self.conn, self.root)["added"], [rel])
        doc = documents.get_doc(self.conn, rel + "/")
        self.assertEqual((doc["kind"], doc["title"]), ("design", "orders"))
        self.assertIn("--- a.html\n<p>hi</p>\n", doc["content"])
        self.assertIn("--- b.png (not stored)", doc["content"])
        self.assertNotIn("approved", doc["content"])
        self.assertEqual((doc["status"], doc["approved_by"], doc["approved_number"]), ("approved", "legacy", 1))
        self.assertFalse(doc["changed_since_approval"])
        self.write(f"{rel}/a.html", "<p>bye</p>\n")
        documents.sync(self.conn, self.root)
        doc = documents.get_doc(self.conn, rel)
        self.assertEqual((doc["status"], doc["latest"], doc["changed_since_approval"]), ("approved", 2, True))

    def test_deleted_file_is_missing_and_kept(self):
        self.write(SPEC, "# Shop\n")
        documents.sync(self.conn, self.root)
        (self.root / SPEC).unlink()
        self.assertEqual(documents.sync(self.conn, self.root)["missing"], [SPEC])
        doc = documents.get_doc(self.conn, SPEC)
        self.assertEqual((doc["missing"], doc["latest"], doc["content"]), (True, 1, "# Shop\n"))
        listed = documents.list_docs(self.conn)
        self.assertEqual([(d["path"], d["missing"]) for d in listed], [(SPEC, True)])
        self.assertNotIn("content", listed[0])

    def test_list_filters_and_unknown_ref(self):
        self.write(SPEC, "# Shop\n")
        self.write("docs/plans/p.md", "# P\n")
        documents.sync(self.conn, self.root)
        self.assertEqual([d["path"] for d in documents.list_docs(self.conn, kind="spec")], [SPEC])
        self.assertEqual(documents.list_docs(self.conn, status="approved"), [])
        with self.assertRaises(BoardError):
            documents.get_doc(self.conn, "docs/specs/none.md")

    def test_path_outside_doc_folders_refused(self):
        self.write("README.md", "# R\n")
        with self.assertRaises(BoardError):
            documents.sync(self.conn, self.root, ["README.md"])

    def test_dot_parts_refused(self):
        # Catches: `docs/design/..` taken as a design folder named ".." (the whole docs/ tree).
        for rel in ("docs/design/..", "docs/design/.", "docs//specs/a.md", "docs/specs/../plans/a.md"):
            with self.assertRaises(BoardError, msg=rel):
                documents.snapshot(self.root, rel)

    # ---- approve / supersede / diff and the `doc` commands ----

    def approved_spec(self):
        self.write(SPEC, "# Shop\n\nold line\n")
        documents.approve(self.conn, self.root, SPEC, by="alice")

    def test_approve_syncs_and_sets_state(self):
        self.approved_spec()
        doc = documents.get_doc(self.conn, SPEC)
        self.assertEqual((doc["status"], doc["approved_number"], doc["approved_by"]), ("approved", 1, "alice"))
        self.assertTrue(doc["approved_at"])

    def test_approve_unknown_path_refused(self):
        with self.assertRaises(BoardError):
            documents.approve(self.conn, self.root, "docs/specs/none.md")

    def test_edit_after_approval_shows_changed_and_diff(self):
        # Catches: an edit after approval going unnoticed.
        self.approved_spec()
        self.conn.commit()
        self.write(SPEC, "# Shop\n\nnew line\n")
        self.assertEqual(run_cli(self.root, "doc", "sync")[0], 0)
        code, out, _ = run_cli(self.root, "doc", "list")
        self.assertRegex(out.splitlines()[0], r"^KIND\s+STATUS\s+CHANGED\s+VERSIONS\s+PATH\s+TITLE")
        self.assertRegex(out.splitlines()[1], r"spec\s+approved\s+yes\s+2\s+" + SPEC)
        diff = run_cli(self.root, "doc", "diff", SPEC)[1]
        self.assertIn("+new line", diff)
        self.assertIn("-old line", diff)
        out = run_cli(self.root, "doc", "show", SPEC, "--version", "1")[1]
        self.assertIn("old line", out)
        self.assertNotIn("new line", out)

    def test_diff_without_approval_is_from_empty_and_explicit_range(self):
        self.write(SPEC, "# Shop\n")
        documents.sync(self.conn, self.root)
        self.assertIn("+# Shop", documents.diff(self.conn, SPEC))
        self.write(SPEC, "# Shop\nx\n")
        documents.sync(self.conn, self.root)
        self.assertEqual(documents.diff(self.conn, SPEC, 1, 2).count("+x"), 1)
        with self.assertRaises(BoardError):
            documents.diff(self.conn, SPEC, 1, 9)

    def test_missing_file_listed_missing(self):
        self.approved_spec()
        self.conn.commit()
        (self.root / SPEC).unlink()
        self.assertRegex(run_cli(self.root, "doc", "list")[1], r"approved\s+missing")

    def test_supersede_sets_both_rows(self):
        self.write(SPEC, "# Shop\n")
        self.write("docs/specs/shop2.md", "# Shop 2\n")
        documents.sync(self.conn, self.root)
        documents.supersede(self.conn, SPEC, "docs/specs/shop2.md")
        old = documents.get_doc(self.conn, SPEC)
        self.assertEqual((old["status"], old["superseded_by"]), ("superseded", "docs/specs/shop2.md"))
        self.assertEqual(documents.get_doc(self.conn, "docs/specs/shop2.md")["status"], "draft")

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

    # ---- approving a plan runs the Files check ----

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
        self.assertNotIn("approved", [d["status"] for d in documents.list_docs(self.conn) if d["path"] == PLAN])

    def test_approve_plan_approved_when_test_in_files(self):
        make_plan_repo(self.root, PLAN, self.plan_missing().replace(
            "- Test: `omi-board/tests/test_a.py`", "- Test: `omi-board/tests/test_a.py`, `omi-board/tests/test_c.py`"))
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r")
        self.assertEqual(code, 0, err)
        self.assertIn(f"{PLAN}: approved v1 by user", out)
        self.assertEqual(documents.get_doc(self.conn, PLAN)["status"], "approved")

    def test_approve_plan_approved_when_unaffected(self):
        make_plan_repo(self.root, PLAN, self.plan_missing("- Unaffected: `omi-board/tests/test_c.py` (fixtures only)\n"))
        self.conn.commit()
        code, _, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r")
        self.assertEqual(code, 0, err)
        self.assertEqual(documents.get_doc(self.conn, PLAN)["status"], "approved")

    def plan_two_tasks(self):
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
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r")
        self.assertEqual(code, 0, err)
        self.assertIn("warning: Task 1: Step 2 runs the whole folder omi-board/tests:"
                      " run only the task's test files (the gate runs the suites) (done task)", out)
        self.assertEqual(documents.get_doc(self.conn, PLAN)["status"], "approved")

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
        code, out, err = run_cli(self.root, "doc", "approve", PLAN, "--repo", "r")
        self.assertEqual(code, 0, err)
        self.assertIn("warning: Task 1: Step 2 runs the whole folder omi-board/tests:"
                      " run only the task's test files (the gate runs the suites) (cancelled task)", out)
        self.assertEqual(documents.get_doc(self.conn, PLAN)["status"], "approved")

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
        self.assertNotIn("approved", [d["status"] for d in documents.list_docs(self.conn) if d["path"] == PLAN])

    def test_approve_plan_no_repo_known_warns_and_approves(self):
        make_plan_repo(self.root, PLAN, self.plan_missing())
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN)
        self.assertEqual(code, 0, err)
        self.assertIn("warning: Files not checked: pass --repo <repo>", out)
        self.assertEqual(documents.get_doc(self.conn, PLAN)["status"], "approved")

    def test_approve_plan_ignores_feature_repo_without_flag(self):
        # Catches: the feature item's repo silently running the check; only an explicit --repo does.
        make_plan_repo(self.root, PLAN, self.plan_missing())
        self.conn.execute("INSERT INTO items(key, project_id, number, kind, title, priority, repo_path, plan_path, plan_task_number)"
                          " VALUES ('OMI-1', 1, 1, 'feature', 'P', 'p2', 'r', ?, 0)", (PLAN,))
        self.conn.commit()
        code, out, err = run_cli(self.root, "doc", "approve", PLAN)
        self.assertEqual(code, 0, err)
        self.assertIn("warning: Files not checked: pass --repo <repo>", out)
        self.assertEqual(documents.get_doc(self.conn, PLAN)["status"], "approved")

    def test_approve_spec_as_today(self):
        self.write(SPEC, "# Shop\n")
        code, out, err = run_cli(self.root, "doc", "approve", SPEC)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), f"{SPEC}: approved v1 by user")
        self.assertNotIn("Files not checked", out)
        self.assertEqual(documents.get_doc(self.conn, SPEC)["status"], "approved")

    def test_approve_unknown_plan_path_refused(self):
        # Catches: --repo swallowing a bad path, or a bogus plan slipping past the check.
        code, _, err = run_cli(self.root, "doc", "approve", "docs/plans/none.md", "--repo", "r")
        self.assertEqual(code, 1)
        self.assertIn("no document", err)


if __name__ == "__main__":
    unittest.main()
