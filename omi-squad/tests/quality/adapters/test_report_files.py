"""Report files adapter (quality/adapters/report_files): acceptance/criteria run files, on a real folder."""
import json
import tempfile
import unittest
from pathlib import Path, PurePath

import helpers  # noqa: F401
from helpers import write_acceptance
from omi_squad.quality.adapters.report_files import ReportFiles, write_criteria
from omi_squad.shared.adapters.git import Git
from omi_squad.shared.domain.squad import Squad


class FakeBoard:
    def __init__(self, items=()):
        self.items = list(items)

    def call(self, *args):
        return list(self.items)


class ReportFilesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.sq = Squad(root=self.root, base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[{"path": "sandbox/api"}], label="x")
        self.board = FakeBoard()
        self.files = ReportFiles(self.sq, self.board, Git())

    def tearDown(self):
        self._tmp.cleanup()

    def _folder(self, key):
        return self.root / ".omi" / "squad" / "runs" / key

    def test_reports_lists_chores_with_acceptance_newest_first(self):
        write_acceptance(self.root, "OMI-1", "sha1", [])
        write_acceptance(self.root, "OMI-2", "sha2", [])
        self.board.items = [
            {"kind": "chore", "title": "Quality control before release of sandbox/api", "key": "OMI-1"},
            {"kind": "chore", "title": "Quality control before release of sandbox/api", "key": "OMI-2"},
            {"kind": "chore", "title": "Quality control before release of sandbox/api", "key": "OMI-3"},
            {"kind": "task", "title": "Quality control before release of sandbox/api", "key": "OMI-4"},
            {"kind": "chore", "title": "Other", "key": "OMI-5"},
        ]
        self.assertEqual(self.files.reports("sandbox/api"), ["OMI-2", "OMI-1"])

    def test_copy_context_copies_cited_docs(self):
        (self.root / "docs" / "plans").mkdir(parents=True)
        (self.root / "docs" / "plans" / "x.md").write_bytes(b"# plan\r\nbytes\n")
        self.files.copy_context("OMI-2", ["docs/plans/x.md", "docs/plans/missing.md"])
        context = self._folder("OMI-2") / "context"
        self.assertEqual((context / "docs" / "plans" / "x.md").read_bytes(), b"# plan\r\nbytes\n")
        self.assertFalse((context / "docs" / "plans" / "missing.md").exists())

    def test_snapshot_board_copies_backup(self):
        backup = self.root / "b.db"
        backup.write_bytes(b"sqlite")
        calls = []
        self.board.call = lambda *args: calls.append(args) or {"path": backup.as_posix()}
        self.files.snapshot_board("OMI-2")
        self.assertEqual(calls, [("backup",)])
        self.assertEqual((self._folder("OMI-2") / "context/board/.omi/board/board.db").read_bytes(), b"sqlite")

    def test_make_run_folder_and_report_round_trip(self):
        self.assertFalse(self.files.has_report("OMI-2"))
        self.files.make_run_folder("OMI-2")
        self.assertTrue(self._folder("OMI-2").is_dir())
        self.files.write_report("OMI-2", "develop: abc123\n\n| id | result |\n")
        self.assertTrue(self.files.has_report("OMI-2"))
        self.assertEqual(self.files.report_sha("OMI-2"), "abc123")
        self.assertEqual(self.files.rows("OMI-2"), [])
        self.files.remove_report("OMI-2")
        self.assertFalse(self.files.has_report("OMI-2"))
        self.assertIsNone(self.files.report_sha("OMI-2"))

    def test_rows_and_criteria_round_trip(self):
        write_acceptance(self.root, "OMI-2", "sha",
                         [("orders.list", "PASS", "seen", "ok", "a.go")])
        rows = self.files.rows("OMI-2")
        self.assertEqual(rows[0]["id"], "orders.list")
        self.assertEqual(rows[0]["result"], "PASS")
        self.files.write_criteria("OMI-2", [{"id": "orders.list", "text": "lists", "source": "spec.md"}])
        self.assertEqual(self.files.criterion_texts("OMI-2"), {"orders.list": "lists"})
        self.assertEqual((self._folder("OMI-2") / "criteria.md").read_text(encoding="utf-8"),
                         "- orders.list: lists (from spec.md)\n")

    def test_criterion_texts_empty_when_no_file(self):
        self.assertEqual(self.files.criterion_texts("OMI-9"), {})

    def test_criterion_sources_reads_the_last_source_and_skips_lines_without_one(self):
        self.files.make_run_folder("OMI-2")
        (self._folder("OMI-2") / "criteria.md").write_text(
            "- orders.list: lists (from spec.md:Acceptance criteria)\n"
            "- orders.detail: wording (from old.md) (from spec.md:Success)\n"
            "- orders.plain: no source\n", encoding="utf-8")
        self.assertEqual(self.files.criterion_sources("OMI-2"),
                         {"orders.list": "spec.md:Acceptance criteria", "orders.detail": "spec.md:Success"})

    def test_criterion_sources_empty_when_no_file(self):
        self.assertEqual(self.files.criterion_sources("OMI-9"), {})

    def test_write_criteria_keeps_a_multiline_text_on_one_line(self):
        self.files.make_run_folder("OMI-2")
        self.files.write_criteria("OMI-2", [{"id": "orders.list", "text": "First line\n  second line",
                                             "source": "spec.md:Success"}])
        self.assertEqual((self._folder("OMI-2") / "criteria.md").read_text(encoding="utf-8"),
                         "- orders.list: First line second line (from spec.md:Success)\n")
        self.assertEqual(self.files.criterion_texts("OMI-2"), {"orders.list": "First line second line"})
        self.assertEqual(self.files.criterion_sources("OMI-2"), {"orders.list": "spec.md:Success"})

    def test_read_workspace_document(self):
        doc = self.root / "docs" / "spec.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("# S\n", encoding="utf-8")
        self.assertEqual(self.files.read("docs/spec.md"), "# S\n")
        self.assertIsNone(self.files.read("docs/none.md"))
        self.assertIsNone(self.files.read("docs"))

    def test_merge_sha_from_state(self):
        folder = self._folder("OMI-2")
        folder.mkdir(parents=True)
        (folder / "state.json").write_text(json.dumps(
            {"merge_result": {"kind": "merged", "detail": "m1", "before_sha": "b1"}}), encoding="utf-8")
        self.assertEqual(self.files.merge_sha("OMI-2"), ("m1", "b1"))
        self.assertEqual(self.files.merge_sha("OMI-9"), (None, None))

    def test_write_criteria_function(self):
        path = self.root / "criteria.md"
        write_criteria(path, [{"id": "a.b", "text": "t", "source": "s.md"}])
        self.assertEqual(path.read_text(encoding="utf-8"), "- a.b: t (from s.md)\n")

    def test_accepts_a_pure_path_root(self):
        # Catches: report file I/O failing when Squad.root is a PurePath (no exists/read_text there).
        sq = Squad(root=PurePath(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                   gate_slots=1, profiles={}, apps=[{"path": "sandbox/api"}], label="x")
        files = ReportFiles(sq, FakeBoard(), Git())
        write_acceptance(self.root, "OMI-2", "sha", [("orders.list", "PASS", "seen", "ok", "a.go")])
        files.make_run_folder("OMI-7")
        files.write_criteria("OMI-2", [{"id": "orders.list", "text": "lists", "source": "spec.md"}])
        self.assertTrue(files.has_report("OMI-2"))
        self.assertEqual(files.report_sha("OMI-2"), "sha")
        self.assertEqual(files.rows("OMI-2")[0]["id"], "orders.list")
        self.assertEqual(files.criterion_texts("OMI-2"), {"orders.list": "lists"})
        self.assertEqual(files.read(".omi/squad/runs/OMI-2/acceptance.md").splitlines()[0], "develop: sha")
        self.assertFalse(files.has_hub("sandbox/api"))
        files.remove_report("OMI-2")
        self.assertFalse(files.has_report("OMI-2"))


if __name__ == "__main__":
    unittest.main()
