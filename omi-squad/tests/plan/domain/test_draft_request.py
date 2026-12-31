"""The review request of a draft plan (plan/domain/draft_request): its text for each round."""
import unittest

import helpers  # noqa: F401
from omi_squad.plan.domain.draft_request import finding_line, request

PLAN = "docs/plans/p.md"
CHECKS = """\
- every caller, copy and other plugin that uses what a task changes is in a task's Files;
- the names, signatures and messages the plan quotes exist as it says;
- what one task needs from another is really made there, and the order of tasks allows it;
- two tasks, or a task and the spec, do not contradict each other;
- every acceptance criterion has a task for each variant it covers (harness, stack, system, role);
- the error and edge cases of a medium or high task are listed;
- an existing test that the change will break is named.

`bug`: the task cannot work as written. `risk`: it will probably cost a round. `q`: only the user can decide. \
A `nit` is not written.
"""
FINDINGS = [
    {"number": 1, "line_start": 12, "task_number": 2, "severity": "bug", "text": "no such function", "answer": "fixed"},
    {"number": 2, "line_start": 3, "task_number": None, "severity": "q", "text": "which port?",
     "answer": "rejected: the user chose 80"}]


def text(**changes):
    given = {"round": 1, "has_spec": False, "designs": [], "has_constraints": False, "changed": None, "findings": []}
    return request(PLAN, "sandbox/api", "OMI-9", **{**given, **changes})


class Request(unittest.TestCase):
    def test_round_1_whole(self):
        got = text(has_spec=True, designs=["docs/design/orders"], has_constraints=True)
        for part in ("draft plan", "Nothing is built yet", "no diff, no gate log and no proof", "/ws/sandbox/api",
                     "/runs/OMI-9/plan.md", "/runs/OMI-9/spec.md", "/runs/OMI-9/design/orders/",
                     "/runs/OMI-9/constraints.md", CHECKS, "Write /runs/OMI-9/review.md",
                     "`plan.md:L<a>: <bug|risk|q>: <text>`", "`No findings.`", "never a `nit`",
                     "Never edit the plan"):
            self.assertIn(part, got)
        for part in ("Read only", "second review", "last round"):
            self.assertNotIn(part, got)

    def test_a_plan_without_spec_design_or_constraints_names_none(self):
        got = text()
        for part in ("spec.md", "/design/", "constraints.md"):
            self.assertNotIn(part, got)

    def test_round_1_of_a_changed_plan_names_the_changed_parts(self):
        got = text(changed={"tasks": [3], "new_tasks": [9], "parts": ["Global Constraints"]})
        self.assertIn("Read only these, and what they touch: Task 3, new Task 9, Global Constraints.", got)
        self.assertIn(CHECKS, got)

    def test_no_change_reads_the_whole_plan(self):
        self.assertNotIn("Read only", text(changed={"tasks": [], "new_tasks": [], "parts": []}))

    def test_round_2_gives_each_finding_with_its_answer(self):
        got = text(round=2, findings=FINDINGS)
        self.assertIn("1. plan.md:L12 [Task 2] bug: no such function\n   Answer: fixed\n"
                      "2. plan.md:L3 q: which port?\n   Answer: rejected: the user chose 80\n", got)
        for part in ("a fix fixes its finding", "a reason holds", "only at the tasks the findings name",
                     "This is the last round", CHECKS):
            self.assertIn(part, got)

    def test_a_finding_line_names_its_task_only_when_it_has_one(self):
        self.assertEqual(["1. plan.md:L12 [Task 2] bug: no such function", "2. plan.md:L3 q: which port?"],
                         [finding_line(f) for f in FINDINGS])
