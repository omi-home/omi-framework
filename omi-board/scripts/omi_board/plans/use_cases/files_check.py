"""Find tests that use a module a plan task modifies but that are neither in the task's Files nor marked Unaffected,
and Run steps that run a whole test folder or test files serially."""
import re

from ..domain.files_fix import add_tests
from ..domain.importers import deleted_modules, importers, moved_names
from ..domain.run_steps import line, run_steps, runs_serially, runs_whole_folder
from ..domain.step_paths import unlisted
from ..domain.test_usage import uses
from ..ports import Ports

_DOTTED = re.compile(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+$")


def _is_dotted_symbol(path: str) -> bool:
    # `omi_board.items` (underscore before the dot) is a symbol; a bare filename (extra.go) has none.
    return _DOTTED.search(path) is not None and "_" in path.split(".", 1)[0]


def _path_error(path: str) -> str | None:
    """Why a Modify path is not a file path (a folder, a dotted symbol), or None."""
    if path.endswith("/"):
        return "is a folder, not a file"
    if "/" not in path and _is_dotted_symbol(path):
        return "is a dotted symbol, not a file path"
    return None


def _is_test(path: str) -> bool:
    parts = path.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1].endswith("_test.py")


def check(p: Ports, plan: dict, task: int | None = None) -> list[dict]:
    if not p.files.has_repo():
        return []
    creates = {path for task in plan["tasks"] for action, path in task["files"] if action == "create"}
    known = lambda path: p.files.is_file(path) or path in creates   # noqa: E731 - one-line predicate
    tests, out = p.files.tests(), []
    created_before: dict[int, set[str]] = {}
    seen: set[str] = set()
    for t in plan["tasks"]:
        created_before[t["number"]] = set(seen)
        seen.update(path for action, path in t["files"] if action == "create")
    sources = None
    for task_row in plan["tasks"]:
        if task is not None and task_row["number"] != task:
            continue
        covered = {path for _, path in task_row["files"]} | set(task_row.get("unaffected", []))
        for module in dict.fromkeys(path for action, path in task_row["files"] if action == "modify"):
            bad = _path_error(module)
            if bad or ("/" in module and not p.files.is_file(module)
                       and module not in created_before[task_row["number"]]):
                finding = {"task": task_row["number"], "kind": "path", "path": module,
                           "reason": bad or "is not a file in the repo and no earlier task creates it"}
                out.append({**finding, "line": line(finding)})
                continue
            for test in tests:
                if test not in covered and uses(test, p.files.read(test), module):
                    finding = {"task": task_row["number"], "test": test, "module": module}
                    out.append({**finding, "line": line(finding)})
        if any(action == "modify" for action, _ in task_row["files"]):
            if sources is None:
                sources = {rel: p.files.read(rel) for rel in p.files.sources()}
            for module in deleted_modules(task_row):
                for src in importers(module, sources):
                    if src not in covered and not _is_test(src):
                        finding = {"task": task_row["number"], "kind": "importer", "path": src,
                                   "module": module, "deleted": True}
                        out.append({**finding, "line": line(finding)})
            for action, module in task_row["files"]:
                if action != "modify" or _path_error(module):
                    continue
                for name in moved_names(task_row, module):
                    for src in importers(module, sources, name=name):
                        if src not in covered and not _is_test(src):
                            finding = {"task": task_row["number"], "kind": "importer", "path": src,
                                       "module": module, "name": name}
                            out.append({**finding, "line": line(finding)})
        for step, command in run_steps(task_row.get("body", "")):
            folder = runs_whole_folder(command)
            if folder:
                finding = {"task": task_row["number"], "step": step, "folder": folder}
                out.append({**finding, "line": line(finding)})
            elif runs_serially(command):   # at most one Run-step finding per step: folder first
                finding = {"task": task_row["number"], "step": step, "serial": True}
                out.append({**finding, "line": line(finding)})
        for path in unlisted(task_row, known):
            finding = {"task": task_row["number"], "kind": "step-file", "path": path}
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
    fixed, inserted = add_tests(plan_text, found, tasks)
    added = [f"added: Task {task}: {path}" for task, path in inserted]
    return fixed, added
