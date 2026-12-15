"""Find tests that use a module a plan task modifies but that are neither in the task's Files nor marked Unaffected.
Static scan with `re` only: no test is run."""
import os
import re
from pathlib import Path

_SUFFIXES = (".py", ".mjs", ".js")
_SKIP = {"venv", "node_modules", "__pycache__", "build", "dist", "target"}   # plus any folder starting with "."


def _target(module_path: str):
    """(package, module, is_entry_script) of a modified file, from its nearest `scripts/` parent folder."""
    parts = module_path.split("/")
    if "scripts" not in parts[:-1]:
        folders = parts[1:-1] if parts[0] == "src" and len(parts) > 1 else parts[:-1]   # src layout: package starts after src/
        return (".".join(folders) or None), Path(parts[-1]).stem, False
    idx = max(i for i, p in enumerate(parts[:-1]) if p == "scripts")
    between = parts[idx + 1:-1]
    stem = Path(parts[-1]).stem
    return (".".join(between) or None), stem, (not between and parts[-1].endswith(".py"))


def _python_uses(text: str, package: str, module: str) -> bool:
    pkg, mod = re.escape(package), re.escape(module)
    if re.search(rf"^[ \t]*import[ \t]+[^\n#]*?\b{pkg}\.{mod}(?!\w)", text, re.M):
        return True
    if re.search(rf"^[ \t]*from[ \t]+{pkg}\.{mod}[ \t]+import\b", text, re.M):
        return True
    for m in re.finditer(rf"^[ \t]*from[ \t]+{pkg}[ \t]+import[ \t]*(\([^)]*\)|[^\n]*)", text, re.M):
        names = re.sub(r"#[^\n]*", "", m.group(1)).strip("() \t\n")
        if any(part.split()[:1] == [module] for part in names.split(",")):
            return True
    return False


def uses(test_path: str, text: str, module_path: str) -> bool:
    package, module, entry = _target(module_path)
    if entry:
        plugin = module_path.split("/")[0]   # a repo-root scripts/ folder has no plugin: any test may use it
        return ((plugin == "scripts" or test_path.split("/")[0] == plugin)
                and re.search(rf"(?<![\w.-]){re.escape(Path(module_path).name)}(?!\w)", text) is not None)
    if module_path.endswith((".js", ".mjs")):
        if not test_path.endswith((".js", ".mjs")):
            return False
        return re.search(rf"""\bimport\b[^;]*?\bfrom\s*["'][^"']*/{re.escape(module)}\.m?js["']""", text) is not None
    return bool(package) and test_path.endswith(".py") and _python_uses(text, package, module)


def _tests(repo_dir: Path) -> list[str]:
    found = []
    for top, dirnames, filenames in os.walk(repo_dir):
        dirnames[:] = [d for d in dirnames if d not in _SKIP and not d.startswith(".")]
        rel = Path(top).relative_to(repo_dir).parts
        if "tests" in rel:
            found += [Path(top, f).relative_to(repo_dir).as_posix() for f in filenames if f.endswith(_SUFFIXES)]
    return sorted(found)


_RUN = re.compile(r"^\s*(?:- \[[ x]\]\s*)?\*{0,2}Step\s+(\S+?)[:.].*$", re.M)
_COMMAND = re.compile(r"^\s*Run:\s*`([^`]+)`", re.M)
_STEP_CMD = re.compile(r"\*\*\s+`([^`]+)`")
_CMD_FOLDER = re.compile(r"(?<![\w./-])([\w.-]+(?:/[\w.-]+)*/tests)(?![\w./-])")


def _run_steps(body: str) -> list[tuple[str, str]]:
    """(step label, command) for each Run: line in a task body, fenced blocks skipped.
    A backticked command on the step line itself is that step's command."""
    steps, label, fenced = [], None, False
    for raw in body.splitlines():
        if raw.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if m := _RUN.match(raw):
            label = m.group(1)
            if cmd := _STEP_CMD.search(raw):
                # command sits outside the bold span, e.g. `- [ ] **Step 4: Run** \`cmd\``
                steps.append((label, cmd.group(1)))
                label = None
            continue
        if label and (m := _COMMAND.match(raw)):
            steps.append((label, m.group(1)))
            label = None
    return steps


def _runs_whole_folder(command: str) -> str | None:
    """The tests folder a Run command points at with no file pattern, or None."""
    for m in _CMD_FOLDER.finditer(command):
        folder = m.group(1)
        after = command[m.end():].strip()
        if after.split()[:1] == ["-p"] or re.match(r"-p\S", after):
            continue   # a discover pattern picks files inside the folder
        if folder.count("/") < 1:
            continue   # require at least a plugin/tests shape
        return folder
    return None


_PYTEST_FILE = re.compile(r"(?<![\w.-])(?:test_\S+\.py|(?<![\w.-])\S+_test\.py)(?:::\S+)?")
_PYTEST = re.compile(r"(?<![\w.-])pytest(?![\w.-])")


def _runs_serially(command: str) -> bool:
    """A pytest Run naming a whole test file (no `::` id, no `-k`) with no `-n` parallel flag."""
    if not _PYTEST.search(command):
        return False
    if re.search(r"(?<![\w.-])-n(?:\s|=|\d)", command):
        return False
    if "::" in command or re.search(r"(?<![\w.-])-k(?:\s|=|\S)", command):
        return False
    return _PYTEST_FILE.search(command) is not None


def check(plan: dict, repo_dir: Path) -> list[dict]:
    repo_dir = Path(repo_dir)
    if not repo_dir.is_dir():
        return []
    tests, cache, out = _tests(repo_dir), {}, []

    def text_of(rel):
        if rel not in cache:
            try:
                cache[rel] = (repo_dir / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                cache[rel] = ""
        return cache[rel]

    for task in plan["tasks"]:
        covered = {p for _, p in task["files"]} | set(task.get("unaffected", []))
        for module in dict.fromkeys(p for action, p in task["files"] if action == "modify"):
            for test in tests:
                if test not in covered and uses(test, text_of(test), module):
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
    return sorted(out, key=lambda f: (f["task"], f.get("test", ""), f.get("folder", ""), f.get("module", "")))


def line(finding: dict) -> str:
    if finding.get("serial"):
        return (f"Task {finding['task']}: Step {finding['step']} runs test files serially:"
                " add -n 10 --dist worksteal, or name test ids")
    if "folder" in finding:
        return (f"Task {finding['task']}: Step {finding['step']} runs the whole folder {finding['folder']}:"
                " run only the task's test files (the gate runs the suites)")
    return (f"Task {finding['task']}: {finding['test']} uses {finding['module']}:"
            " add it to Files or mark it Unaffected")
