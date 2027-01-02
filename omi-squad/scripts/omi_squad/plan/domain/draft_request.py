"""The review of a draft plan as text: the request, and what is read in the plan and in the review (pure)."""
import re

from ...pipeline.domain.findings import FINDING, HEADING, PREVIOUS, new_findings, unread_verdict

LABEL = "plan-review"

# Word for word from "What the reviewer checks" in the design of the draft review.
CHECKS = """\
- every caller, copy and other plugin that uses what a task changes is in a task's Files;
- the names, signatures and messages the plan quotes exist as it says;
- what one task needs from another is really made there, and the order of tasks allows it;
- two tasks, or a task and the spec, do not contradict each other;
- every acceptance criterion has a task for each variant it covers (harness, stack, system, role);
- the error and edge cases of a medium or high task are listed;
- an existing test that the change will break is named.

`bug`: the task cannot work as written. `risk`: it will probably cost a round. `q`: only the user can decide. \
A `nit` is not written."""

# A line number and later a severity with a colon, however it is written: `plan.md:120: **Bug**: `.
_FINDING_LIKE = re.compile(r"[:L]\d+.*\b(bug|risk|q)\b\W{0,3}:", re.I)
_NO_FINDINGS = re.compile(r"^\s*(?:- )?(?:\*\*)?No findings\.?(?:\*\*)?\.?\s*$", re.M)
_TASK = re.compile(r"### Task (\d+(?:\.\d+)?):")
_PLAIN_FINDING = re.compile(
    r"^(?:[-*] )?(?:\d+\. )?`?(plan\.md:L\d+(?:-L?\d+)?):?(?: \[Task \d+(?:\.\d+)?\])?:? "
    r"(bug|risk|nit|q): (.*)$")


def task_numbers(plan: str) -> list[int | str]:
    """The number of each `### Task <n>:` heading, without those in code fences (fences as omi-board reads them)."""
    numbers, fenced = [], False
    for line in plan.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (found := _TASK.match(line)):
            text = found.group(1)
            numbers.append(text if "." in text else int(text))
    return numbers


def _on_the_plan(line: str) -> bool:
    """False for a finding line the board would record wrongly: one on another file, whose line number is none of
    the plan's, or one with no text, which the board skips without a word."""
    line += " "   # `new_findings` strips the space FINDING ends with
    found = FINDING.match(line)
    return found.group(1) in (None, "plan.md") and bool(line[found.end():].strip())


def unreadable(review: str) -> bool:
    """True when a review holds something that would be lost or recorded wrongly, so nothing of it may be recorded.
    Lines of its "Previous findings" section are left to `new_findings`."""
    counted = new_findings(review)
    if unread_verdict(review) or not (counted or _NO_FINDINGS.search(review)):
        return True
    if not all(_on_the_plan(line) for severity, line in counted if severity != "nit"):
        return True
    inside = False
    for line in review.splitlines():
        if HEADING.match(line) or PREVIOUS.match(line):
            inside = bool(PREVIOUS.match(line))
        if not inside and _FINDING_LIKE.search(line) and not FINDING.match(line):
            return True
    return False


def plain_findings(review: str) -> str:
    """Rewrite each finding that names its task as `plan.md:L<a>: <severity>: <text>`; leave other lines alone."""
    inside, lines = False, []
    for line in review.splitlines():
        if HEADING.match(line) or PREVIOUS.match(line):
            inside = bool(PREVIOUS.match(line))
        lines.append(line if inside else _PLAIN_FINDING.sub(r"\1: \2: \3", line))
    return "\n".join(lines) + ("\n" if review.endswith("\n") else "")


def finding_line(finding: dict) -> str:
    """One finding of the board's review as main and the reviewer read it."""
    task = f" [Task {finding['task_number']}]" if finding["task_number"] is not None else ""
    return f"{finding['number']}. plan.md:L{finding['line_start']}{task} {finding['severity']}: {finding['text']}"


def _changed_parts(changed: dict | None) -> list[str]:
    if not changed:
        return []
    return [*(f"Task {n}" for n in changed["tasks"]), *(f"new Task {n}" for n in changed["new_tasks"]),
            *changed["parts"]]


def request(plan_rel: str, repo: str, key: str, *, round: int, has_spec: bool, designs: list[str],
            has_constraints: bool, changed: dict | None, findings: list[dict]) -> str:
    """`designs` are the workspace folders `docs/design/<feature>`; `changed` and `findings` are those of the
    board's `review-show`."""
    folder = f"/runs/{key}"
    lines = [f"# Review of a draft plan: {plan_rel}", "",
             "This is a draft plan. Nothing is built yet: there is no diff, no gate log and no proof.", "",
             f"- The repo: /ws/{repo}. Read its code to prove the plan wrong.",
             f"- The plan: {folder}/plan.md. Never edit the plan."]
    if has_spec:
        lines.append(f"- Its spec: {folder}/spec.md.")
    lines += [f"- Its design: {folder}/design/{rel.rsplit('/', 1)[-1]}/." for rel in designs]
    if has_constraints:
        lines.append(f"- The project's constraints, which bind the plan: {folder}/constraints.md.")
    lines.append("")
    parts = _changed_parts(changed)
    if round == 1 and parts:
        lines += ["The plan was reviewed before and changed since. "
                  f"Read only these, and what they touch: {', '.join(parts)}. "
                  "A task named here that the plan no longer has was removed.", ""]
    if round == 2:
        lines += ["This is the second review. The findings of the first one, with the answer to each "
                  "(their lines are those of the plan as it was then):", ""]
        for finding in findings:
            lines += [finding_line(finding), f"   Answer: {finding['answer']}"]
        look = ("Look only at the tasks the findings name and at these parts, which changed since the first review "
                f"and which nobody has read: {', '.join(parts)}. "
                "A task named here that the plan no longer has was removed." if parts else
                "Look only at the tasks the findings name.")
        lines += ["", "Check that a fix fixes its finding and that a reason holds. " + look,
                  "Restate each earlier finding in a `## Previous findings` section at the end of review.md, "
                  "in the form `- fixed: <finding line>` or `- open: <finding line>`. Write each one that is still "
                  "open again as a finding line above that section; when there is none, write `No findings.` there.",
                  "This is the last round.", ""]
    lines += ["Check:", "", CHECKS, "",
              f"Write {folder}/review.md, one finding per line, with the line number in plan.md:",
              "`plan.md:L<a>: <bug|risk|q>: <text>`, or `No findings.`; never a `nit`.",
              "A finding always names the line of plan.md, also when its cause is in the repo's code: "
              "the code's path goes into the text."]
    return "\n".join(lines) + "\n"
