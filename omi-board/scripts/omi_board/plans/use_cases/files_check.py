"""Find tests that use a module a plan task modifies but that are neither in the task's Files nor marked Unaffected,
and Run steps that run a whole test folder or test files serially."""
from ..domain.run_steps import _run_steps, _runs_serially, _runs_whole_folder, line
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
        for step, command in _run_steps(task.get("body", "")):
            folder = _runs_whole_folder(command)
            if folder:
                finding = {"task": task["number"], "step": step, "folder": folder}
                out.append({**finding, "line": line(finding)})
            elif _runs_serially(command):   # at most one Run-step finding per step: folder first
                finding = {"task": task["number"], "step": step, "serial": True}
                out.append({**finding, "line": line(finding)})
        for path in unlisted(task, known):
            finding = {"task": task["number"], "kind": "step-file", "path": path}
            out.append({**finding, "line": line(finding)})
    return sorted(out, key=lambda f: (f["task"], f.get("test", ""), f.get("folder", ""), f.get("module", ""),
                                      f.get("path", "")))
