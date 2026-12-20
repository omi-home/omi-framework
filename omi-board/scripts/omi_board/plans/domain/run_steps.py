"""The Run steps of a plan task (whole test folders, serial test files) and the text line of a files-check finding."""
import re

_RUN = re.compile(r"^\s*(?:- \[[ x]\]\s*)?\*{0,2}Step\s+(\S+?)[:.].*$", re.M)
_COMMAND = re.compile(r"^\s*Run:\s*`([^`]+)`", re.M)
_STEP_CMD = re.compile(r"\*\*\s+`([^`]+)`")
_CMD_FOLDER = re.compile(r"(?<![\w./-])([\w.-]+(?:/[\w.-]+)*/tests)(?![\w./-])")


def run_steps(body: str) -> list[tuple[str, str]]:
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


def runs_whole_folder(command: str) -> str | None:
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


def runs_serially(command: str) -> bool:
    """A pytest Run naming a whole test file (no `::` id, no `-k`) with no `-n` parallel flag."""
    if not _PYTEST.search(command):
        return False
    if re.search(r"(?<![\w.-])-n(?:\s|=|\d)", command):
        return False
    if "::" in command or re.search(r"(?<![\w.-])-k(?:\s|=|\S)", command):
        return False
    return _PYTEST_FILE.search(command) is not None


def line(finding: dict) -> str:
    if finding.get("kind") == "path":
        reason = finding.get("reason") or "is not a file in the repo and no earlier task creates it"
        return f"Task {finding['task']}: {finding['path']} {reason}"
    if finding.get("kind") == "importer":
        what = f"imports {finding['module']}"
        if finding.get("name"):
            what = f"imports {finding['name']} from {finding['module']}"
        elif finding.get("deleted"):
            what = f"imports {finding['module']}, which this task deletes"
        return f"Task {finding['task']}: {finding['path']} {what}: add it to Files or mark it Unaffected"
    if finding.get("kind") == "caller":
        return (f"Task {finding['task']}: {finding['path']} calls {finding['name']} from {finding['module']}:"
                " add it to Files or mark it Unaffected")
    if finding.get("kind") == "step-file":
        return (f"Task {finding['task']}: step names {finding['path']}, which is not in its Files:"
                " add it (Modify or Test) or reword the step")
    if finding.get("serial"):
        return (f"Task {finding['task']}: Step {finding['step']} runs test files serially:"
                " add -n 10 --dist worksteal, or name test ids")
    if "folder" in finding:
        return (f"Task {finding['task']}: Step {finding['step']} runs the whole folder {finding['folder']}:"
                " run only the task's test files (the gate runs the suites)")
    return (f"Task {finding['task']}: {finding['test']} uses {finding['module']}:"
            " add it to Files or mark it Unaffected")
