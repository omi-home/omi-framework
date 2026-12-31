"""next_profile: after two failed rounds on one profile, the next counted round uses another profile."""
import unittest

from fake_ports import FakeState, pipeline_fake_ports
from omi_squad.pipeline.use_cases.next_profile import forget_failure, next_profile
from omi_squad.shared.domain.errors import SquadError


def row(profile, outcome="ok", slot="engineer"):
    return {"slot": slot, "profile": profile, "outcome": outcome}


class Board:
    """A board double: shows one item's level, scripts pick_for and the agent-run rows."""

    def __init__(self, level="medium", answers=(), runs=None):
        self.level, self.answers, self.calls, self.listed = level, list(answers), [], []
        self.runs = [row("A")] if runs is None else list(runs)

    def show(self, key):
        return {"key": key, "effective_level": self.level}

    def call(self, *args):
        self.listed.append(args)
        return {"runs": list(self.runs)}

    def pick_for(self, role, level, exclude=()):
        self.calls.append((role, level, tuple(exclude)))
        answer = self.answers.pop(0) if self.answers else SquadError(f"quota: no {role} profile of level {level} can run")
        if isinstance(answer, Exception):
            raise answer
        return {"profile": answer} if isinstance(answer, str) else answer


class Agents:
    """The agents port with the meta of the role's last run file."""

    def __init__(self, last=None):
        self.last, self.calls = last, []

    def last_run(self, key, role):
        self.calls.append((key, role))
        return self.last


def ports(board, state, agents):
    return pipeline_fake_ports(board=board, state=state, agents=agents)


class NextProfile(unittest.TestCase):
    def test_no_earlier_ok_engineer_run_counts_nothing(self):
        board, state, agents = Board(runs=()), FakeState(), Agents(last=None)
        self.assertIsNone(next_profile(ports(board, state, agents), "OMI-2"))
        self.assertEqual(agents.calls, [("OMI-2", "engineer")])
        self.assertEqual(board.calls, [])
        self.assertEqual(board.listed, [("agent-run", "list", "OMI-2")])
        saved = state.load("OMI-2")
        self.assertNotIn("profile_fails", saved)
        self.assertNotIn("round_failed_profile", saved)

    def test_only_ok_engineer_rows_are_judged(self):
        board = Board(runs=[row("B", "error"), row("C", "ok", slot="reviewer")])
        state, agents = FakeState(), Agents(last={"profile": "B"})
        self.assertIsNone(next_profile(ports(board, state, agents), "OMI-2"))
        self.assertEqual(board.calls, [])
        self.assertNotIn("profile_fails", state.load("OMI-2"))

    def test_named_profile_stays_but_the_failure_is_counted(self):
        board = Board(answers=["C"])
        state = FakeState({"OMI-2": {"named_profile": "A", "profile_fails": {"A": 1}}})
        agents = Agents(last={"profile": "A"})
        self.assertIsNone(next_profile(ports(board, state, agents), "OMI-2"))
        self.assertEqual(board.calls, [])
        saved = state.load("OMI-2")
        self.assertEqual(saved["profile_fails"], {"A": 2})
        self.assertEqual(saved["round_failed_profile"], "A")

    def test_one_failure_keeps_the_last_profile(self):
        board, state, agents = Board(), FakeState(), Agents(last={"profile": "A"})
        self.assertIsNone(next_profile(ports(board, state, agents), "OMI-2"))
        self.assertEqual(board.calls, [])
        saved = state.load("OMI-2")
        self.assertEqual(saved["profile_fails"], {"A": 1})
        self.assertEqual(saved["round_failed_profile"], "A")

    def test_two_failures_pick_excluding_profiles_with_two_or_more(self):
        board = Board(level="medium", answers=["C"])
        state = FakeState({"OMI-2": {"profile_fails": {"B": 2, "A": 1}}})
        agents = Agents(last={"profile": "A"})
        self.assertEqual(next_profile(ports(board, state, agents), "OMI-2"), "C")
        self.assertEqual(board.calls, [("engineer", "medium", ("A", "B"))])
        saved = state.load("OMI-2")
        self.assertEqual(saved["profile_fails"], {"A": 2, "B": 2})
        self.assertEqual(saved["round_failed_profile"], "A")

    def test_quota_error_tries_the_next_level_up_to_high(self):
        board = Board(level="low", answers=[
            SquadError("quota: no engineer profile of level low can run; A: off"),
            SquadError("quota: no engineer profile of level medium can run; A: resting"),
            "C",
        ])
        state = FakeState({"OMI-2": {"profile_fails": {"A": 1}}})
        agents = Agents(last={"profile": "A"})
        self.assertEqual(next_profile(ports(board, state, agents), "OMI-2"), "C")
        self.assertEqual(board.calls, [
            ("engineer", "low", ("A",)),
            ("engineer", "medium", ("A",)),
            ("engineer", "high", ("A",)),
        ])

    def test_no_level_has_a_profile_returns_none(self):
        board = Board(level="medium", answers=[
            SquadError("quota: no engineer profile of level medium can run"),
            SquadError("quota: no engineer profile of level high can run"),
        ])
        state = FakeState({"OMI-2": {"profile_fails": {"A": 1}}})
        agents = Agents(last={"profile": "A"})
        self.assertIsNone(next_profile(ports(board, state, agents), "OMI-2"))
        self.assertEqual(board.calls, [("engineer", "medium", ("A",)), ("engineer", "high", ("A",))])

    def test_other_squad_error_is_raised(self):
        board = Board(level="medium", answers=[SquadError("role 'eng' must be one of engineer, reviewer")])
        state = FakeState({"OMI-2": {"profile_fails": {"A": 1}}})
        agents = Agents(last={"profile": "A"})
        with self.assertRaisesRegex(SquadError, "role 'eng'"):
            next_profile(ports(board, state, agents), "OMI-2")
        self.assertEqual(state.load("OMI-2")["profile_fails"], {"A": 2})

    def test_infra_row_is_not_charged_and_the_judged_profile_is(self):
        # Catches: charging the profile of an infra/error run, or losing A's earlier charge after a refund.
        board = Board(level="medium", answers=["B"], runs=[row("A"), row("B", "error")])
        state = FakeState({"OMI-2": {"profile_fails": {"A": 1}}})
        agents = Agents(last={"profile": "B"})
        self.assertEqual(next_profile(ports(board, state, agents), "OMI-2"), "B")
        saved = state.load("OMI-2")
        self.assertEqual((saved["profile_fails"], saved["round_failed_profile"]), ({"A": 2}, "A"))
        self.assertEqual(board.calls, [("engineer", "medium", ("A",))])

        board.runs.append(row("B"))
        self.assertIsNone(next_profile(ports(board, state, agents), "OMI-2"))
        saved = state.load("OMI-2")
        self.assertEqual((saved["profile_fails"], saved["round_failed_profile"]), ({"A": 2, "B": 1}, "B"))

    def test_named_profile_stays_in_use_after_an_infra_stop(self):
        # Catches: comparing named_profile with the judged row's profile instead of the last run file.
        board = Board(level="medium", answers=["C"], runs=[row("A"), row("B", "error")])
        state = FakeState({"OMI-2": {"named_profile": "B", "profile_fails": {"A": 1}}})
        agents = Agents(last={"profile": "B"})
        self.assertIsNone(next_profile(ports(board, state, agents), "OMI-2"))
        self.assertEqual(board.calls, [])
        self.assertEqual(state.load("OMI-2")["profile_fails"], {"A": 2})

    def test_forget_failure_takes_one_back(self):
        state = {"profile_fails": {"A": 2, "B": 1}, "round_failed_profile": "A", "attempts": 4}
        forget_failure(state)
        self.assertEqual(state, {"profile_fails": {"A": 1, "B": 1}, "attempts": 4})

    def test_forget_failure_removes_a_single_count(self):
        state = {"profile_fails": {"A": 1}, "round_failed_profile": "A"}
        forget_failure(state)
        self.assertEqual(state, {"profile_fails": {}})

    def test_forget_failure_does_nothing_without_a_counted_failure(self):
        state = {"profile_fails": {"A": 2}, "attempts": 3}
        forget_failure(state)
        self.assertEqual(state, {"profile_fails": {"A": 2}, "attempts": 3})


if __name__ == "__main__":
    unittest.main()
