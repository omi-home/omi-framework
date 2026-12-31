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
