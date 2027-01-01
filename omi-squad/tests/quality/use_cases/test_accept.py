"""The release-notes lines of what quality control did not really verify, and accepting CANNOT_CHECK rows."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import helpers  # noqa: F401  (puts the plugin scripts on sys.path)
from fake_ports import FakeWarnings
from omi_squad.quality.adapters.report_files import ReportFiles
from omi_squad.quality.domain.report import partial_line
from omi_squad.quality.use_cases import accept as accept_module
from omi_squad.quality.use_cases.accept import accept, not_verified
from omi_squad.shared.adapters.git import Git
from omi_squad.shared.domain.errors import InfraError
from omi_squad.shared.domain.paths import runs_dir
from omi_squad.shared.domain.squad import Squad


HEAD = "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
PARTIAL_REPORT = ("develop: abc123\npartial: 0 of 2 criteria kept\n\n" + HEAD
                  + "| OMI-1.1 | PASS | ran it |  |  |\n"
                    "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
WHOLE_REPORT = ("develop: abc123\n\n" + HEAD
                + "| OMI-1.1 | PASS | ran it |  |  |\n"
                  "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")


class FakeBoard:
    """The quality chore OMI-2 and the feature OMI-1 with its merged task OMI-3."""

    def __init__(self):
        self.feature = {"key": "OMI-1", "kind": "feature", "status": "in_review",
                        "links": [{"kind": "spec", "target": "docs/specs/s.md"}]}

    def show(self, key):
        assert key == "OMI-1", key
        return self.feature

    def call(self, verb, *args):
        if verb == "move":
            key, flag, status = args
            assert (key, flag) == ("OMI-1", "--status"), args
            self.feature["status"] = status
            return None
        return [{"kind": "chore", "title": "Quality control before release of sandbox/api", "key": "OMI-2"},
                self.feature, {"kind": "task", "key": "OMI-3", "status": "done", "parent": "OMI-1"}]


class Accept(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[{"path": "sandbox/api"}], label="x")
        self.board, self.warnings, self.develop = FakeBoard(), FakeWarnings(), "abc123"
        self.reports = ReportFiles(self.sq, self.board, Git())
        self.reports.make_run_folder("OMI-2")
        self.p = SimpleNamespace(
            reports=self.reports, board=self.board, warnings=self.warnings,
            docs=SimpleNamespace(read=lambda path: "## Acceptance criteria\n- It runs\n- It shows a page\n"),
            git=SimpleNamespace(hub_sha=lambda repo: self.develop),
            release=SimpleNamespace(plugins=lambda host: None, last_tag=lambda host, pattern: None),
            state=SimpleNamespace(merge_sha=lambda key: ("abc123", None)))

    def tearDown(self):
        self._tmp.cleanup()

    def test_accept_of_a_partial_report_keeps_the_partial_line(self):
        self.reports.write_report("OMI-2", PARTIAL_REPORT)
        result = accept(self.p, self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])
        text = self.reports.report_text("OMI-2")
        self.assertEqual(text.splitlines()[1], "partial: 0 of 2 criteria kept")
        self.assertEqual(partial_line(text), "partial: 0 of 2 criteria kept")
        rows = {r["id"]: r for r in self.reports.rows("OMI-2")}
        self.assertEqual(rows["OMI-1.2"]["evidence"], "accepted: checked by hand")

    def test_accept_of_a_whole_report_writes_no_partial_line(self):
        self.reports.write_report("OMI-2", WHOLE_REPORT)
        result = accept(self.p, self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])
        self.assertIsNone(partial_line(self.reports.report_text("OMI-2")))

    def test_accept_of_the_last_open_row_sets_the_feature_done(self):
        self.reports.write_report("OMI-2", WHOLE_REPORT)
        accept(self.p, self.sq, "sandbox/api", None, "checked by hand")
        self.assertEqual((self.board.feature["status"], self.warnings.lines), ("done", []))

    def test_accept_of_one_of_two_open_rows_leaves_the_feature_in_review(self):
        self.reports.write_report("OMI-2", WHOLE_REPORT.replace("PASS", "CANNOT_CHECK"))
        accept(self.p, self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(self.board.feature["status"], "in_review")

    def test_accept_on_a_report_of_an_older_develop_moves_no_feature(self):
        # Catches: a feature `done` on a report that says nothing about what was merged since.
        self.develop = "def456"
        self.reports.write_report("OMI-2", WHOLE_REPORT)
        result = accept(self.p, self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])
        self.assertIn("accepted: checked by hand", self.reports.report_text("OMI-2"))
        self.assertEqual(self.board.feature["status"], "in_review")

    def test_a_board_that_fails_leaves_the_report_unchanged(self):
        # Catches: an error shown for an accept that was already written.
        self.reports.write_report("OMI-2", WHOLE_REPORT)
        with mock.patch.object(accept_module, "features_since", side_effect=InfraError("board: busy")), \
                self.assertRaises(InfraError):
            accept(self.p, self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(self.reports.report_text("OMI-2"), WHOLE_REPORT)


SHARED_SPEC = "## Acceptance criteria\n- It runs\n"


class SharedSpecBoard:
    """Two features with one spec, a merged task under OMI-2, and no OMI-8 (deleted)."""

    def __init__(self, statuses):
        links = [{"kind": "spec", "target": "docs/specs/s.md"}]
        self.items = {key: {"key": key, "kind": "feature", "status": status, "repo": "sandbox/api",
                            "links": links} for key, status in statuses.items()}
        self.items["OMI-3"] = {"key": "OMI-3", "kind": "task", "status": "done",
                               "parent": "OMI-2", "repo": "sandbox/api"}
        self.items["OMI-9"] = {"key": "OMI-9", "kind": "chore",
                               "title": "Quality control before release of sandbox/api", "repo": "sandbox/api"}

    def show(self, key):
        assert key != "OMI-8", "a deleted key was asked of the board"
        return self.items[key]

    def call(self, verb, *args):
        if verb == "list":
            rows = list(self.items.values())
            if "--status" in args:
                rows = [r for r in rows if r.get("status") == args[args.index("--status") + 1]]
            if "--repo" in args:
                rows = [r for r in rows if r.get("repo") == args[args.index("--repo") + 1]]
            return rows
        if verb == "move":
            key, flag, status = args
            assert flag == "--status"
            self.items[key]["status"] = status
        return None


class SharedCriterion(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[{"path": "sandbox/api"}], label="x")
        self.board = SharedSpecBoard({"OMI-1": "in_review", "OMI-2": "in_review"})
        self.warnings, self.develop = FakeWarnings(), "abc123"
        self.reports = ReportFiles(self.sq, self.board, Git())
        self.reports.make_run_folder("OMI-9")
        self.p = SimpleNamespace(
            reports=self.reports, board=self.board, warnings=self.warnings,
            docs=SimpleNamespace(read=lambda path: SHARED_SPEC),
            git=SimpleNamespace(hub_sha=lambda repo: self.develop, before=lambda *a: False),
            release=SimpleNamespace(plugins=lambda host: None, last_tag=lambda host, pattern: None),
            state=SimpleNamespace(merge_sha=lambda key: (self.develop, None)))

    def tearDown(self):
        self._tmp.cleanup()

    def accept_last_open(self, rows):
        self.reports.write_report("OMI-9", "develop: abc123\n\n" + HEAD + rows)
        return accept(self.p, self.sq, "sandbox/api", None, "checked by hand")

    def test_a_shared_criterion_keeps_the_reports_id_when_one_feature_reopened(self):
        # Catches: criteria taken from features_since only, which drops a reopened feature and its row's id.
        self.board.items["OMI-1"]["status"] = "in_progress"
        self.accept_last_open("| OMI-1.1 | PASS | ran it |  |  |\n")
        self.assertEqual((self.board.items["OMI-1"]["status"], self.board.items["OMI-2"]["status"]),
                         ("in_progress", "done"))
        self.assertEqual(self.warnings.lines, [])

    def test_a_shared_criterion_settles_both_when_both_are_in_review(self):
        self.accept_last_open("| OMI-1.1 | PASS | ran it |  |  |\n")
        self.assertEqual((self.board.items["OMI-1"]["status"], self.board.items["OMI-2"]["status"]),
                         ("done", "done"))

    def test_a_feature_deleted_since_the_report_is_left_out(self):
        self.accept_last_open("| OMI-1.1 | PASS | ran it |  |  |\n| OMI-8.1 | PASS | ran it |  |  |\n")
        self.assertEqual((self.board.items["OMI-1"]["status"], self.board.items["OMI-2"]["status"]),
                         ("done", "done"))

    def test_a_shared_criterion_of_a_deleted_feature_settles_the_other(self):
        # Catches: a deleted feature's PASS row not counting for the other feature that shares its criterion.
        del self.board.items["OMI-1"]
        (runs_dir(self.sq, "OMI-9") / "criteria.md").write_text(
            "- OMI-1.1: It runs (from docs/specs/s.md:Acceptance criteria)\n", encoding="utf-8")
        self.accept_last_open("| OMI-1.1 | PASS | ran it |  |  |\n")
        self.assertEqual(self.board.items["OMI-2"]["status"], "done")
        self.assertEqual(self.warnings.lines, [])

    def test_a_cannot_check_row_of_a_deleted_feature_does_not_settle_the_other(self):
        del self.board.items["OMI-1"]
        (runs_dir(self.sq, "OMI-9") / "criteria.md").write_text(
            "- OMI-1.1: It runs (from docs/specs/s.md:Acceptance criteria)\n"
            "- OMI-1.2: It shows a page (from docs/specs/s.md:Acceptance criteria)\n", encoding="utf-8")
        self.reports.write_report("OMI-9", "develop: abc123\n\n" + HEAD
                                  + "| OMI-1.1 | CANNOT_CHECK | no browser |  |  |\n"
                                    "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        accept(self.p, self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(self.board.items["OMI-2"]["status"], "in_review")

    def test_a_deleted_features_row_with_another_text_does_not_settle_the_other(self):
        del self.board.items["OMI-1"]
        (runs_dir(self.sq, "OMI-9") / "criteria.md").write_text(
            "- OMI-1.1: Something else (from docs/specs/s.md:Acceptance criteria)\n", encoding="utf-8")
        self.accept_last_open("| OMI-1.1 | PASS | ran it |  |  |\n")
        self.assertEqual(self.board.items["OMI-2"]["status"], "in_review")

    def test_a_wrapped_success_paragraph_shared_with_a_deleted_feature_settles_the_other(self):
        # Catches: a multi-line criterion written across lines in criteria.md, so its source and text are lost.
        self.p.docs.read = lambda path: "## Success\nThe feature runs\n\n  and shows a page.\n"
        del self.board.items["OMI-1"]
        self.reports.write_criteria("OMI-9", [{"id": "OMI-1.1", "text": "The feature runs\n\n  and shows a page.",
                                               "source": "docs/specs/s.md:Success"}])
        self.accept_last_open("| OMI-1.1 | PASS | ran it |  |  |\n")
        self.assertEqual(self.board.items["OMI-2"]["status"], "done")


def row(id_, result, evidence, accepted=None):
    return {"id": id_, "result": result, "evidence": evidence, "accepted": accepted, "text": f"text of {id_}"}


class NotVerified(unittest.TestCase):
    def test_accepted_and_stand_in_rows_are_listed(self):
        # Catches: a criterion checked only against a stand-in released as if it ran on real Docker.
        rows = [row("OMI-1.1", "PASS", "ran it"),
                row("OMI-1.2", "PASS", "not on real Docker: a fake client"),
                row("OMI-1.3", "CANNOT_CHECK", "accepted: by hand", accepted="by hand")]
        self.assertEqual(not_verified(rows), ["- OMI-1.2: text of OMI-1.2 (not on real Docker: a fake client)",
                                              "- OMI-1.3: text of OMI-1.3 (by hand)"])


if __name__ == "__main__":
    unittest.main()
