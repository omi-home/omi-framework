"""start and settle: a feature's status before and after a quality control run, on a scripted board."""
import unittest
from types import SimpleNamespace

from fake_ports import FakeWarnings
from omi_squad.quality.use_cases.parent_status import settle, start
from omi_squad.shared.domain.errors import InfraError


class FakeBoard:
    """Statuses by key; `refuse` are the calls (as tuples of arguments) that raise."""

    def __init__(self, statuses, refuse=()):
        self.statuses, self.refuse, self.moves = dict(statuses), set(refuse), []

    def _check(self, *args):
        if args in self.refuse:
            raise InfraError("board: busy")

    def show(self, key):
        self._check("show", key)
        return {"key": key, "status": self.statuses[key]}

    def call(self, *args):
        self._check(*args)
        verb, key, flag, status = args
        assert (verb, flag) == ("move", "--status"), args
        self.moves.append((key, status))
        self.statuses[key] = status


def ports(statuses, refuse=()):
    return SimpleNamespace(board=FakeBoard(statuses, refuse), warnings=FakeWarnings())


def crit(feature, number=1, text="It runs", source="docs/specs/s.md:Acceptance criteria"):
    return {"id": f"{feature}.{number}", "feature": feature, "text": text, "source": source}


def row(id_, result="PASS", accepted=None):
    return {"id": id_, "feature": id_.rsplit(".", 1)[0], "result": result, "accepted": accepted, "text": "It runs"}


class Start(unittest.TestCase):
    def test_each_feature_goes_to_in_qc(self):
        p = ports({"OMI-1": "in_review", "OMI-4": "done"})
        start(p, [{"key": "OMI-1", "has_plan": False, "plan_review": None}, {"key": "OMI-4"}])
        self.assertEqual(p.board.statuses, {"OMI-1": "in_qc", "OMI-4": "in_qc"})
        self.assertEqual(p.warnings.lines, [])   # no plan (or a board that does not say): no review to miss

    def test_a_plan_review_that_is_not_clean_is_a_warning(self):
        for review, warned in ((None, True), ({"state": "running", "findings": None}, True),
                               ({"state": "open", "findings": 2}, True), ({"state": "clean", "findings": None}, False)):
            with self.subTest(review=review):
                p = ports({"OMI-1": "in_review"})
                start(p, [{"key": "OMI-1", "has_plan": True, "plan_review": review}])
                self.assertEqual(p.warnings.lines,
                                 ["OMI-1: no clean plan review since its last task or bug"] if warned else [])
                self.assertEqual(p.board.statuses, {"OMI-1": "in_qc"})

    def test_a_refused_move_is_a_warning_and_the_next_feature_still_moves(self):
        p = ports({"OMI-1": "in_review", "OMI-4": "in_review"}, [("move", "OMI-1", "--status", "in_qc")])
        start(p, [{"key": "OMI-1"}, {"key": "OMI-4"}])
        self.assertEqual(p.board.statuses, {"OMI-1": "in_review", "OMI-4": "in_qc"})
        self.assertEqual(p.warnings.lines, ["OMI-1: status not set to in_qc: board: busy"])


class Settle(unittest.TestCase):
    def settled(self, criteria, rows, **statuses):
        p = ports({key.replace("_", "-"): status for key, status in statuses.items()})
        settle(p, criteria, rows)
        self.assertEqual(p.warnings.lines, [])
        return p.board.statuses

    def test_each_feature_by_its_own_rows(self):
        self.assertEqual(self.settled([crit("OMI-1", text="a"), crit("OMI-4", text="b")],
                                      [row("OMI-1.1"), row("OMI-4.1", "FAIL")], OMI_1="in_qc", OMI_4="in_qc"),
                         {"OMI-1": "done", "OMI-4": "in_review"})

    def test_a_shared_criterion_counts_for_both(self):
        # Catches: the second feature waiting for a row of its own id, which merge_equal took away.
        for result, status in (("PASS", "done"), ("FAIL", "in_review")):
            with self.subTest(result):
                self.assertEqual(self.settled([crit("OMI-1"), crit("OMI-4")], [row("OMI-1.1", result)],
                                              OMI_1="in_qc", OMI_4="in_qc"), {"OMI-1": status, "OMI-4": status})

    def test_every_criterion_needs_a_pass_or_accepted_row(self):
        criteria = [crit("OMI-1", 1, "a"), crit("OMI-1", 2, "b")]
        for name, rows, status in (
                ("no rows", [], "in_review"),
                ("one without a row", [row("OMI-1.1")], "in_review"),
                ("only the last one passes", [row("OMI-1.1", "FAIL"), row("OMI-1.2")], "in_review"),
                ("one not checked", [row("OMI-1.1"), row("OMI-1.2", "CANNOT_CHECK")], "in_review"),
                ("accepted", [row("OMI-1.1"), row("OMI-1.2", "CANNOT_CHECK", "by hand")], "done")):
            with self.subTest(name):
                self.assertEqual(self.settled(criteria, rows, OMI_1="in_qc"), {"OMI-1": status})

    def test_features_without_written_criteria_are_not_mixed_up(self):
        # Catches: a row looked up by its text, which both features share.
        criteria = [crit("OMI-1", text="no written criteria", source="none"),
                    crit("OMI-4", text="no written criteria", source="none")]
        self.assertEqual(self.settled(criteria, [row("OMI-1.1", "FAIL"), row("OMI-4.1")],
                                      OMI_1="in_qc", OMI_4="in_qc"), {"OMI-1": "in_review", "OMI-4": "done"})

    def test_only_a_feature_in_qc_or_in_review_moves(self):
        for before, after in (("in_qc", "done"), ("in_review", "done"), ("in_progress", "in_progress"),
                              ("cancelled", "cancelled")):
            with self.subTest(before):
                self.assertEqual(self.settled([crit("OMI-1")], [row("OMI-1.1")], OMI_1=before), {"OMI-1": after})

    def test_a_failing_board_is_a_warning_and_the_next_feature_still_moves(self):
        for call in (("show", "OMI-1"), ("move", "OMI-1", "--status", "done")):
            with self.subTest(call=call):
                p = ports({"OMI-1": "in_qc", "OMI-4": "in_qc"}, [call])
                settle(p, [crit("OMI-1"), crit("OMI-4")], [row("OMI-1.1")])
                self.assertEqual(p.board.statuses, {"OMI-1": "in_qc", "OMI-4": "done"})
                self.assertEqual(p.warnings.lines, ["OMI-1: status not set to done: board: busy"])


if __name__ == "__main__":
    unittest.main()
