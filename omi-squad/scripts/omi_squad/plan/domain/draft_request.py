"""The review request of a draft plan: what the reviewer reads, checks and writes (pure)."""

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
    if parts := _changed_parts(changed):
        lines += ["The plan was reviewed before and changed since. "
                  f"Read only these, and what they touch: {', '.join(parts)}. "
                  "A task named here that the plan no longer has was removed.", ""]
    if round == 2:
        lines += ["This is the second review. The findings of the first one, with the answer to each "
                  "(their lines are those of the plan as it was then):", ""]
        for finding in findings:
            lines += [finding_line(finding), f"   Answer: {finding['answer']}"]
        lines += ["", "Check that a fix fixes its finding and that a reason holds. Look only at the tasks the findings "
                  "name. Write a finding that is still open again, as a new finding line. "
                  "This is the last round.", ""]
    lines += ["Check:", "", CHECKS, "",
              f"Write {folder}/review.md, one finding per line, with the line number in plan.md:",
              "`plan.md:L<a>: <bug|risk|q>: <text>`, or `No findings.`; never a `nit`."]
    return "\n".join(lines) + "\n"
