"""Run files: a task's run folder (`.omi/squad/runs/<KEY>/`) and the workspace files a use case reads."""
import tempfile
import unittest
from pathlib import Path, PurePath

from omi_squad.shared.adapters.run_files import RunFiles
from omi_squad.shared.domain.squad import Squad


class RunFilesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.sq = Squad(root=PurePath(self._tmp.name), base_branch="develop", max_parallel=1,
                        max_attempts=3, gate_slots=1, profiles={}, apps=[], label="x")
        self.files = RunFiles(self.sq)
        self.runs = self.root / ".omi" / "squad" / "runs" / "OMI-2"

    def tearDown(self):
        self._tmp.cleanup()

    def test_write_creates_the_run_folder_and_reads_back(self):
        # Catches: the first write of a task failing because its run folder is not there yet.
        self.files.write("OMI-2", "task.md", "a\nb\n")
        self.assertEqual((self.runs / "task.md").read_bytes(), b"a\nb\n")
        self.assertEqual(self.files.read("OMI-2", "task.md"), "a\nb\n")

    def test_write_keeps_lf_line_ends(self):
        self.files.write("OMI-2", "summary.md", "x\ny\n")
        self.assertNotIn(b"\r\n", (self.runs / "summary.md").read_bytes())

    def test_read_missing_is_none(self):
        self.assertIsNone(self.files.read("OMI-2", "report.md"))

    def test_append_adds_to_the_end(self):
        self.files.append("OMI-2", "summary.md", "one\n")
        self.files.append("OMI-2", "summary.md", "two\n")
        self.assertEqual(self.files.read("OMI-2", "summary.md"), "one\ntwo\n")

    def test_remove_and_exists(self):
        self.files.write("OMI-2", "report.md", "Status: DONE\n")
        self.assertTrue(self.files.exists("OMI-2", "report.md"))
        self.files.remove("OMI-2", "report.md")
        self.assertFalse(self.files.exists("OMI-2", "report.md"))
        self.files.remove("OMI-2", "report.md")   # already gone: no error

    def test_names_globs_sorted(self):
        for name in ("run-2.json", "run-1.json", "limited-1.json"):
            self.files.write("OMI-2", name, "{}")
        self.assertEqual(self.files.names("OMI-2", "run-*.json"), ["run-1.json", "run-2.json"])
        self.assertEqual(self.files.names("OMI-3", "run-*.json"), [])

    def test_move_replaces_the_target(self):
        self.files.write("OMI-2", "review.md", "new")
        self.files.write("OMI-2", "review-1.md", "old")
        self.files.move("OMI-2", "review.md", "review-1.md")
        self.assertFalse(self.files.exists("OMI-2", "review.md"))
        self.assertEqual(self.files.read("OMI-2", "review-1.md"), "new")

    def test_path_names_the_file_in_the_run_folder(self):
        self.assertEqual(Path(self.files.path("OMI-2", "task.md")), self.runs / "task.md")

    def test_read_workspace(self):
        (self.root / "docs" / "plans").mkdir(parents=True)
        (self.root / "docs" / "plans" / "shop.md").write_text("# Shop\n", encoding="utf-8")
        self.assertEqual(self.files.read_workspace("docs/plans/shop.md"), "# Shop\n")
        self.assertIsNone(self.files.read_workspace("docs/plans/none.md"))
        self.assertIsNone(self.files.read_workspace("docs/plans"))   # a folder is no file


if __name__ == "__main__":
    unittest.main()
