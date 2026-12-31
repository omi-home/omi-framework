"""return_lint: omi-lint's violations go back to the engineer before the gate, uncounted and at most twice."""
import json
import unittest

from fake_ports import FakeFiles, FakeState, lint_payload, pipeline_fake_ports, violation
from omi_squad.agents.domain.report import Outcome
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.pipeline.use_cases.return_lint import return_lint
from omi_squad.shared.domain.errors import InfraError
from omi_squad.shared.domain.squad import Squad

LOST = violation("lost-tests", "a_test.go", "loses 5 test definitions (-5 +0)", fix="restore them")


class Engineer:
    """The agents port of an engineer whose runs end with the scripted lint results (None: no result)."""

    def __init__(self, runs, results=(), outcome=Outcome("ok", "")):
        self.runs, self.results, self.outcome, self.resumed = runs, list(results), outcome, []

    def refresh_packet(self, key):
        pass

    def resume(self, key, message_file, profile=None, prefer=None):
        self.resumed.append((message_file, profile))
        result = self.results.pop(0) if self.results else None
        if result is not None:
            self.runs.write(key, "lint-result.json", json.dumps(result))
        return self.outcome


class ReturnLint(unittest.TestCase):
    def setUp(self):
        self.sq = Squad(root=None, base_branch="develop", max_parallel=1, max_attempts=3, gate_slots=1,
                        profiles={}, apps=[], label="x")
        self.runs, self.state, self.nudged = FakeFiles(), FakeState(), []

    def _return(self, first, *later, report="Status: DONE\nRulings: none\n", outcome=Outcome("ok", ""),
                profile=None):
        """return_lint after a run that ended with `first`; its resumes end with `later`. Returns its stop."""
        self.runs.write("OMI-2", "report.md", report)
        if first is not None:
            self.runs.write("OMI-2", "lint-result.json", json.dumps(first))
        self.engineer = Engineer(self.runs, later, outcome)
        self.ports = pipeline_fake_ports(state=self.state, runs=self.runs, agents=self.engineer)
        return return_lint(self.ports, self.sq, "OMI-2", self._nudge, profile=profile)

    def _nudge(self, p, sq, key, stop, profile=None):
        self.nudged.append((stop, profile))
        return stop

    def _messages(self):
        return [message for message, _ in self.engineer.resumed]

    def test_violation_returns_uncounted(self):
        # Catches: the return counted as an attempt, or a message without the violation, the report or the check.
        self.assertIsNone(self._return(lint_payload(LOST), lint_payload(), profile="eng-b"))
        self.assertEqual(self.engineer.resumed, [("/runs/OMI-2/lint-1.md", "eng-b")])
        self.assertEqual(self.nudged, [(None, "eng-b")])
        self.assertEqual(self.runs.read("OMI-2", "lint-1.md"),
                         "omi-lint refuses the change. Nothing is counted yet: fix these, commit, and write "
                         "/runs/OMI-2/report.md again in full.\n"
                         "- a_test.go: [lost-tests] loses 5 test definitions (-5 +0) → restore them\n"
                         "Check with: python3 /opt/omi/omi-lint/scripts/omi-lint.py check --root /ws "
                         "--task /runs/OMI-2/lint.json\n")
        state = self.state.load("OMI-2")
        self.assertEqual((state["attempts"], state["lint_returns"]), (0, 1))

    def test_the_message_ends_with_the_linters_last_lines(self):
        linters = violation("linters", "api", "`ruff` exited 1")
        self._return(lint_payload(linters, linter_output="a.py:1: unused"))
        self.assertTrue(self.runs.read("OMI-2", "lint-1.md").endswith(
            "lint.json\nLast lines of the linters:\n```\na.py:1: unused\n```\n"))

    def test_no_linter_lines_without_a_linters_violation(self):
        self._return(lint_payload(LOST))
        self.assertTrue(self.runs.read("OMI-2", "lint-1.md").endswith("lint.json\n"))

    def test_third_violation_goes_to_the_gate(self):
        # Catches: an engineer that never fixes it resumed for ever, or the third result kept for a later round.
        bad = lint_payload(LOST)
        self.assertIsNone(self._return(bad, bad, bad, bad))
        self.assertEqual(self._messages(), ["/runs/OMI-2/lint-1.md", "/runs/OMI-2/lint-2.md"])
        self.assertFalse(self.runs.exists("OMI-2", "lint-result.json"))

    def test_ruled_scope_path_is_not_returned(self):
        # Catches: a file the engineer explained for main sent back to it twice first.
        result = lint_payload(violation("scope", "b.go"))
        self._return(result, report="Status: DONE\nRulings: Ruling: b.go needed for the wiring\n")
        self.assertEqual(self._messages(), [])
        self._return(result)
        self.assertEqual(self._messages(), ["/runs/OMI-2/lint-1.md"])

    def test_uncollected_is_not_returned(self):
        # Catches: the engineer asked to fix a verify command only main can change.
        self.assertIsNone(self._return(lint_payload(violation("uncollected-test", "t/test_a.py"))))
        self.assertEqual(self._messages(), [])

    def test_blocked_report_is_not_returned(self):
        # Catches: an engineer waiting for an answer told to fix a half-done change.
        self.assertIsNone(self._return(lint_payload(LOST), report="Status: BLOCKED\nQuestion: which?\n"))
        self.assertEqual(self._messages(), [])

    def test_result_is_read_once(self):
        # Catches: a result returned again after a run that left none.
        self.assertIsNone(self._return(lint_payload(LOST)))
        self.assertEqual(self._messages(), ["/runs/OMI-2/lint-1.md"])
        self.assertIsNone(return_lint(self.ports, self.sq, "OMI-2", self._nudge))
        self.assertEqual(len(self._messages()), 1)

    def test_quota_stop_ends_it(self):
        # Catches: a stop of the resume dropped, so the gate runs on the refused change or a second return starts.
        stop = self._return(lint_payload(LOST), lint_payload(LOST), outcome=Outcome("quota", "all rest"))
        self.assertEqual(stop, Stop("OMI-2", "quota", "all rest"))
        self.assertEqual(len(self._messages()), 1)
        self.assertEqual(self.nudged, [(stop, None)])
        self.assertEqual(self.state.load("OMI-2").get("lint_returns", 0), 0)

    def test_infra_stop_is_not_counted(self):
        # Catches: an infra stop of the resume counted as a lint return, so the cut-off uses up one of the two.
        stop = self._return(lint_payload(LOST), lint_payload(LOST), outcome=Outcome("infra", "cut off"))
        self.assertEqual(stop, Stop("OMI-2", "infra", "cut off"))
        self.assertEqual(len(self._messages()), 1)
        self.assertEqual(self.state.load("OMI-2").get("lint_returns", 0), 0)

    def test_infra_error_is_not_counted(self):
        # Catches: a return counted before its resume, so a failed resume uses up one of the two returns.
        class Broken(Engineer):
            def resume(self, key, message_file, profile=None, prefer=None):
                self.resumed.append((message_file, profile))
                raise InfraError("resume cut off")

        self.runs.write("OMI-2", "report.md", "Status: DONE\nRulings: none\n")
        self.runs.write("OMI-2", "lint-result.json", json.dumps(lint_payload(LOST)))
        self.engineer = Broken(self.runs)
        self.ports = pipeline_fake_ports(state=self.state, runs=self.runs, agents=self.engineer)
        with self.assertRaises(InfraError):
            return_lint(self.ports, self.sq, "OMI-2", self._nudge)
        self.assertEqual(self.state.load("OMI-2").get("lint_returns", 0), 0)


if __name__ == "__main__":
    unittest.main()
