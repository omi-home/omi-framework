"""The review request of a draft plan (plan/domain/draft_request): its text for each round."""
import unittest

import helpers  # noqa: F401
from omi_squad.pipeline.domain.findings import new_findings
from omi_squad.plan.domain.draft_request import finding_line, plain_findings, request, task_numbers, unreadable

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
                     "Never edit the plan",
                     "always names the line of plan.md, also when its cause is in the repo's code",
                     "the code's path goes into the text"):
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
        for part in ("a fix fixes its finding", "a reason holds", "Look only at the tasks the findings name.",
                     "Restate each earlier finding in a `## Previous findings` section at the end of review.md, "
                     "in the form `- fixed: <finding line>` or `- open: <finding line>`. Write each one that is still "
                     "open again as a finding line above that section; when there is none, write `No findings.` "
                     "there.", "This is the last round", CHECKS):
            self.assertIn(part, got)
        self.assertNotIn("Write a finding that is still open again, as a new finding line.", got)

    def test_round_2_with_changed_parts_names_them_without_read_only(self):
        got = text(round=2, findings=FINDINGS,
                   changed={"tasks": [3], "new_tasks": [], "parts": ["Global Constraints"]})
        self.assertNotIn("Read only", got)
        self.assertIn("Look only at the tasks the findings name and at these parts, which changed since the "
                      "first review and which nobody has read: Task 3, Global Constraints. "
                      "A task named here that the plan no longer has was removed.", got)

    def test_round_2_with_unchanged_parts_has_no_changed_parts_sentence(self):
        got = text(round=2, findings=FINDINGS,
                   changed={"tasks": [], "new_tasks": [], "parts": []})
        self.assertNotIn("Read only", got)
        self.assertIn("Look only at the tasks the findings name.", got)
        self.assertNotIn("which nobody has read", got)
        self.assertNotIn("A task named here that the plan no longer has was removed.", got)

    def test_a_finding_line_names_its_task_only_when_it_has_one(self):
        self.assertEqual(["1. plan.md:L12 [Task 2] bug: no such function", "2. plan.md:L3 q: which port?"],
                         [finding_line(f) for f in FINDINGS])


class Unreadable(unittest.TestCase):
    def test_a_review_that_is_not_read_whole(self):
        for review in ("plan.md:120: bug: x", "plan.md:L5: Bug: x", "plan.md:L5: **bug**: x",
                       "plan.md:L5: bug: x\nplan.md:120: risk: y", "plan.md, L5 (Task 2): bug: x",
                       "plan.md:L5: nit: x\nplan.md:L6: Q: y", "No findings.\nplan.md:120: risk: y"):
            with self.subTest(review=review):
                self.assertTrue(unreadable(review))

    def test_a_review_with_nothing_counted_must_say_so(self):
        for review in ("I could not read the plan", "I have No findings. yet", "## Previous findings\n- fixed: it"):
            with self.subTest(review=review):
                self.assertTrue(unreadable(review))
        for review in ("No findings.", "No findings", "- No findings.", "**No findings.**", "- **No findings**.",
                       "No findings.\nVerdict: ship", "plan.md:L5: nit: x"):
            with self.subTest(review=review):
                self.assertFalse(unreadable(review))

    def test_a_verdict_to_fix_with_nothing_counted(self):
        self.assertTrue(unreadable("No findings.\nVerdict: fix"))

    def test_a_finding_with_no_text(self):
        self.assertTrue(unreadable("plan.md:L5: bug: "))

    def test_a_finding_on_another_file(self):
        self.assertTrue(unreadable("src/a.go:L9: bug: x"))
        for review in ("L9: bug: x", "plan.md:L9: bug: x", "src/a.go:L9: nit: x\nplan.md:L9: q: y"):
            with self.subTest(review=review):
                self.assertFalse(unreadable(review))

    def test_the_previous_findings_section_is_left_to_new_findings(self):
        section = "No findings.\n\n## Previous findings\n- fixed: plan.md:120: Bug: x\n"
        self.assertFalse(unreadable(section))
        self.assertTrue(unreadable(f"{section}\n## More\nplan.md:120: bug: y\n"))

    def test_a_review_in_the_asked_round_2_form(self):
        fixed = "plan.md:L12: bug: no such function"
        opened = "plan.md:L3: q: which port?"
        review = f"{opened}\n\n## Previous findings\n- fixed: {fixed}\n- open: {opened}\n"
        self.assertEqual([("q", opened)], new_findings(review))
        self.assertFalse(unreadable(review))


class PlainFindings(unittest.TestCase):
    def test_plain_findings_reads_each_form(self):
        rows = [
            ("plan.md:L12 [Task 2] bug: x", "plan.md:L12: bug: x", True),
            ("plan.md:L12 [Task 5.1] bug: x", "plan.md:L12: bug: x", True),
            ("1. plan.md:L12 [Task 2] bug: x", "plan.md:L12: bug: x", True),
            ("2. plan.md:L3 q: which port?", "plan.md:L3: q: which port?", True),
            ("- plan.md:L12-L14 [Task 2]: risk: x", "plan.md:L12-L14: risk: x", True),
            ("plan.md:L12: [Task 2] bug: x", "plan.md:L12: bug: x", True),
            ("plan.md:L12: bug: x", "plan.md:L12: bug: x", True),
            ("plan.md:L12 [Task 2] Bug: x", "plan.md:L12 [Task 2] Bug: x", False),
            ("src/a.go:L9 [Task 2] bug: x", "src/a.go:L9 [Task 2] bug: x", False),
            ("## Previous findings\n1. plan.md:L12 [Task 2] bug: x",
             "## Previous findings\n1. plan.md:L12 [Task 2] bug: x", None),
        ]
        for given, expected, readable in rows:
            with self.subTest(given=given):
                got = plain_findings(given)
                self.assertEqual(expected, got)
                if readable is None:
                    self.assertEqual([], new_findings(got))
                else:
                    self.assertEqual(not readable, unreadable(got))
                    if readable:
                        self.assertEqual(1, len(new_findings(got)))

    def test_every_line_the_request_shows_is_read_back(self):
        for finding in FINDINGS:
            with self.subTest(finding=finding):
                plain = plain_findings(finding_line(finding))
                self.assertEqual([(finding["severity"], plain)], new_findings(plain))
                self.assertFalse(unreadable(plain))


class DraftReviewChore(unittest.TestCase):
    def test_the_label_lives_in_the_domain(self):
        from omi_squad.plan.domain import draft_request
        self.assertEqual(getattr(draft_request, "LABEL", None), "plan-review")


class TaskNumbers(unittest.TestCase):
    def test_each_heading_outside_a_code_fence(self):
        self.assertEqual([1, 3], task_numbers("# P\n### Task 1: a\n```\n### Task 9: no\n```\n### Task 3: b\n"
                                              "#### Task 4: no\nsee ### Task 5: no\n"))

    def test_numbers_of_sub_tasks(self):
        self.assertEqual([5, "5.1", "5.10", 6], task_numbers(
            "# P\n### Task 5: a\n### Task 5.1: b\n```\n### Task 5.9: no\n```\n### Task 5.10: c\n### Task 6: d\n"))
