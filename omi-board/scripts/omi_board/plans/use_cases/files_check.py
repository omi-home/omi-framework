"""Find tests that use a module a plan task modifies but that are neither in the task's Files nor marked Unaffected,
and Run steps that run a whole test folder or test files serially."""
from ..domain.files_fix import add_tests
from ..domain.run_steps import line, run_steps, runs_serially, runs_whole_folder
from ..domain.step_paths import unlisted
from ..domain.test_usage import uses
from ..ports import Ports


def check(p: Ports, plan: dict) -> list[dict]:
    if not p.files.has_repo():
        return []
    creates = {path for task in plan["tasks"] for action, path in task["files"] if action == "create"}
    known = lambda path: p.files.is_file(path) or path in creates   # noqa: E731 - one-line predicate
    tests, out = p.files.tests(), []
    for task in plan["tasks"]:
        covered = {path for _, path in task["files"]} | set(task.get("unaffected", []))
        for module in dict.fromkeys(path for action, path in task["files"] if action == "modify"):
            for test in tests:
                if test not in covered and uses(test, p.files.read(test), module):
                    finding = {"task": task["number"], "test": test, "module": module}
                    out.append({**finding, "line": line(finding)})
        for step, command in run_steps(task.get("body", "")):
            folder = runs_whole_folder(command)
            if folder:
                finding = {"task": task["number"], "step": step, "folder": folder}
                out.append({**finding, "line": line(finding)})
            elif runs_serially(command):   # at most one Run-step finding per step: folder first
                finding = {"task": task["number"], "step": step, "serial": True}
                out.append({**finding, "line": line(finding)})
        for path in unlisted(task, known):
            finding = {"task": task["number"], "kind": "step-file", "path": path}
            out.append({**finding, "line": line(finding)})
    return sorted(out, key=lambda f: (f["task"], f.get("test", ""), f.get("folder", ""), f.get("module", ""),
                                      f.get("path", "")))


def fix(p: Ports, plan_path, plan_text: str, plan: dict, tasks: set[int] | None) -> tuple[str, list[str]]:
    """`--fix`: add each missing-test finding's test to its task's Files.

    Returns (fixed text, `added: Task n: <path>` lines). None tasks means every task of the
    plan that is not done or cancelled on the board (read through the plans port). The caller
    (entry) writes the text back: use cases do no file I/O.
    """
    if tasks is None:
        closed = p.plans.closed_tasks(p.files.relative(plan_path))
        tasks = {task["number"] for task in plan["tasks"] if task["number"] not in closed}
    found = check(p, plan)
    fixed = add_tests(plan_text, found, tasks)
    added, seen = [], set()
    for finding in found:
        key = (finding.get("task"), finding.get("test"))
        if key in seen or finding.get("task") not in tasks or "test" not in finding:
            continue
        seen.add(key)
        # Only a line the fix actually inserted is reported (a path the task already lists is not).
        if add_tests(plan_text, [finding], {finding["task"]}) != plan_text:
            added.append(f"added: Task {finding['task']}: {finding['test']}")
    return fixed, added
