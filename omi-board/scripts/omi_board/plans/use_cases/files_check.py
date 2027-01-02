"""Find tests that use a module a plan task modifies but that are neither in the task's Files nor marked Unaffected,
and Run steps that run a whole test folder or test files serially."""
import re

from ...shared.domain.task_number import order
from ..domain.callers import callers, definitions
from ..domain.e2e_usage import commands as e2e_commands, prepare as prepare_e2e
from ..domain.file_notes import deleted_modules, moved_names
from ..domain.files_fix import add_tests
from ..domain.importers import importers
from ..domain.plan_paths import is_test, own_folder, path_error
from ..domain.registrars import registrars
from ..domain.run_steps import line, run_steps, runs_serially, runs_whole_folder
from ..domain.step_paths import unlisted
from ..domain.usage_scan import uses
from ..ports import Ports


def check(p: Ports, plan: dict, task: int | str | None = None) -> list[dict]:
    if not p.files.has_repo():
        return []
    creates = {path for task in plan["tasks"] for action, path in task["files"] if action == "create"}
    known = lambda path: p.files.is_file(path) or path in creates   # noqa: E731 - one-line predicate
    repo_name = p.files.repo_name()
    tests, out = p.files.tests(), []
    created_before: dict[int | str, set[str]] = {}
    seen: set[str] = set()
    for t in plan["tasks"]:
        created_before[t["number"]] = set(seen)
        seen.update(path for action, path in t["files"] if action == "create")
    texts: dict[str, str] = {}
    text_of = lambda test: texts[test] if test in texts else texts.setdefault(test, p.files.read(test))   # noqa: E731
    sources = None
    e2e_reached: dict[tuple[str, str], set[str]] = {}
    e2e_prepared: dict[str, object] = {}
    for task_row in plan["tasks"]:
        if task_row.get("group"):
            continue
        if task is not None and task_row["number"] != task:
            continue
        covered = {path for _, path in task_row["files"]} | set(task_row.get("unaffected", []))
        own: set[str] = set()
        for action, path in task_row["files"]:
            if action not in ("create", "modify", "test") or path in own:
                continue
            rest = own_folder(path, repo_name)
            if not rest or p.files.is_folder(path.removesuffix(rest).rstrip("/")):
                continue   # the repo holds that folder: the first part of the written path, inside it
            own.add(path)
            reason = f"starts with the repo's own folder: write {rest}"
            finding = {"task": task_row["number"], "kind": "path", "path": path, "reason": reason}
            out.append({**finding, "line": line(finding)})
        for module in dict.fromkeys(path for action, path in task_row["files"] if action == "modify"):
            if module in own:
                continue
            if not p.files.is_file(module) and module not in created_before[task_row["number"]]:
                finding = {"task": task_row["number"], "kind": "path", "path": module,
                           "reason": path_error(module)
                           or "is not a file in the repo and no earlier task creates it"}
                out.append({**finding, "line": line(finding)})
                continue
            importing = set()
            for test in tests:
                if test not in covered and uses(test, text_of(test), module):
                    importing.add(test)
                    finding = {"task": task_row["number"], "test": test, "module": module}
                    out.append({**finding, "line": line(finding)})
            if p.files.is_file(module):
                if sources is None:
                    sources = {rel: p.files.read(rel) for rel in p.files.sources()}
                for registrar in registrars(module, sources):
                    for test in tests:
                        if test not in covered and test not in importing and uses(test, text_of(test), registrar):
                            importing.add(test)
                            finding = {"task": task_row["number"], "test": test, "module": module}
                            out.append({**finding, "line": line(finding)})
            e2e_tests = [test for test in tests if test not in covered and test not in importing and test.split("/")[0] == module.split("/")[0]
                         and "/tests/e2e/" in f"/{test}/" and test.endswith(".py")]
            if e2e_tests and module.endswith(".py"):
                parts = module.split("/")
                scripts = max((i for i, part in enumerate(parts[:-1]) if part == "scripts"), default=-1)
                package_dir = "/".join(parts[:scripts + 2]) if scripts >= 0 and scripts + 2 < len(parts) else ""
                if package_dir:
                    if sources is None:
                        sources = {rel: p.files.read(rel) for rel in p.files.sources()}
                    if package_dir not in e2e_prepared:
                        e2e_prepared[package_dir] = prepare_e2e(sources, package_dir)
                    prepared = e2e_prepared[package_dir]
                    for test in e2e_tests:
                        key = (test, package_dir)
                        if key not in e2e_reached:
                            e2e_reached[key] = set().union(
                                *(prepared.reach(command) for command in e2e_commands(text_of(test))))
                        if module in e2e_reached[key]:
                            finding = {"task": task_row["number"], "test": test, "module": module}
                            out.append({**finding, "line": line(finding)})

            # Callers of a changed function named in the note: a JS module is skipped (Python ast only).
            if module.endswith(".py") and not path_error(module) and p.files.is_file(module):
                defined = definitions(p.files.read(module))
                names = []
                for raw in (task_row.get("body") or "").splitlines():
                    if raw.strip().startswith("-") and "Modify:" in raw and f"`{module}`" in raw:
                        for span in re.findall(r"`([^`]+)`", raw):
                            word = span.strip().split("(")[0].strip()
                            if re.fullmatch(r"[A-Za-z_]\w*", word or "") \
                                    and word in defined and word not in names:
                                names.append(word)
                for name in names:
                    if sources is None:
                        sources = {rel: p.files.read(rel) for rel in p.files.sources()}
                    for src in callers(module, sources, name):
                        if src not in covered and not is_test(src):
                            finding = {"task": task_row["number"], "kind": "caller", "path": src,
                                       "module": module, "name": name}
                            out.append({**finding,
                                        "line": f"Task {task_row['number']}: {src} calls {name} from {module}:"
                                                " add it to Files or mark it Unaffected"})
        deleted = deleted_modules(task_row)
        moved = [(module, name) for action, module in task_row["files"] if action == "modify"
                 and not path_error(module) for name in moved_names(task_row, module)]
        if deleted or moved:
            if sources is None:
                sources = {rel: p.files.read(rel) for rel in p.files.sources()}
            for module in deleted:
                for src in importers(module, sources):
                    if src not in covered and not is_test(src):
                        finding = {"task": task_row["number"], "kind": "importer", "path": src,
                                   "module": module, "deleted": True}
                        out.append({**finding, "line": line(finding)})
            for module, name in moved:
                for src in importers(module, sources, name=name):
                    if src not in covered and not is_test(src):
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
    return sorted(out, key=lambda f: (order(f["task"]), f.get("test", ""), f.get("folder", ""),
                                      f.get("module", ""), f.get("path", "")))


def fix(p: Ports, plan_path, plan_text: str, plan: dict,
        tasks: set[int | str] | None) -> tuple[str, list[str]]:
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
