"""Judge a committed change against its task: scope, losses, duplicates, collection.

Violations come out in the rule order of the Global Constraints. `allow` turns rules off
(`tests` silences the lost-test and duplicate rules, `comments` the lost-comment rules);
`hidden-test` is never silenced, because pytest would never run such a test. A `Ruling:` line of the
report excuses a file outside Files (still a violation, marked `ruled`) and a lost comment (only `ruled`);
never a lost test, assertion or shortcut marker."""
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath

from omi_lint.change.domain.branches import new_branches
from omi_lint.change.domain.collected import uncollected
from omi_lint.change.domain.coverage import added_lines
from omi_lint.change.domain.diff_counts import count_comments, count_tests, is_test_file, matches_test_glob
from omi_lint.change.domain.loss_rules import lost_comments, lost_tests
from omi_lint.change.domain.proof import parse_proofs
from omi_lint.change.domain.rulings import comments_excused, scope_excused
from omi_lint.change.domain.python_tests import new_duplicates, new_hidden
from omi_lint.change.domain.scope import split_scope
from omi_lint.change.domain.task_file import LintTask
from omi_lint.change.ports import ChangeSource
from omi_lint.shared.domain.violation import Violation

_SCOPE_FIX = 'undo the change, or name the path in a "Ruling:" line of the report with the reason'
_COLLECT_FIX = "main adds it to a verify command in .omi/omi-setting.json"
_RULE_ORDER = ("scope", "lost-tests", "lost-asserts", "lost-comments", "lost-shortcuts",
               "duplicate-test", "hidden-test", "uncollected-test", "proof")
_PROOF_FIX = "correct the line; prove it again when the code changed"
_PROOF_FORM = 'is not "Proof: <file>:<line> <change> -> <test> failed"'
_UNPROVEN_FIX = "prove it, or say in the report why it needs no proof"


@dataclass
class ChangeResult:
    violations: list[Violation] = field(default_factory=list)
    auto_scope: list[str] = field(default_factory=list)
    ruled: list[Violation] = field(default_factory=list)   # excused by a `Ruling:` line of the report
    uncommitted: int = 0
    unproven: list[Violation] = field(default_factory=list)


def _candidates(path: str, repo: str) -> list[str]:
    """The proof path as written, then without `<repo>/` or the repo's last folder in front."""
    found = [path]
    for prefix in dict.fromkeys(f"{p}/" for p in (repo.strip("/"), PurePosixPath(repo).name) if p):
        if path.startswith(prefix):
            found.append(path.removeprefix(prefix))
    return found


def _in_repo(path: str) -> bool:
    """False for an absolute path (POSIX or Windows) or one with `..`: git refuses to read it."""
    windows = PureWindowsPath(path)
    return not windows.anchor and ".." not in windows.parts


def _proof_files(path: str, task: LintTask, source: ChangeSource, changed: list[str]) -> list[str]:
    """The files a proof path names: the changed ones it is or ends, else an unchanged one at HEAD
    when the change touches a test (a task that adds only tests proves on production code)."""
    candidates = _candidates(path, task.repo)
    for name in candidates:
        if matched := [c for c in changed if c == name or c.endswith("/" + name)]:
            return matched
    if any(is_test_file(c) for c in changed):
        return [name for name in candidates if _in_repo(name) and source.head_text(name)][:1]
    return []


def _proof_violations(task: LintTask, source: ChangeSource, changed: list[str],
                      report: str | None) -> list[Violation]:
    if report is None or "proof" in task.allow:
        return []
    proofs, malformed = parse_proofs(report)
    found = [Violation("proof", task.report, n, _PROOF_FORM, _PROOF_FIX) for n in malformed]
    for proof in proofs:
        matched = _proof_files(proof.path, task, source, changed)
        if not matched:
            found.append(Violation("proof", task.report, proof.report_line,
                                   f"names {proof.path}, which this change does not touch; "
                                   "paths are relative to the repo root", _PROOF_FIX))
            continue
        counts = [len(text.splitlines()) if (text := source.head_text(c)) else None for c in matched]
        present = [n for n in counts if n is not None]
        past = [line for line in proof.lines if present and all(n < line for n in present)]
        if past:
            found.append(Violation("proof", task.report, proof.report_line,
                                   f"names line {past[0]} of {proof.path}, "
                                   f"which has {present[0]} lines",
                                   _PROOF_FIX))
            continue
        for name in proof.tests:
            if not source.has_test(name):
                found.append(Violation("proof", task.report, proof.report_line,
                                       f"names the test {name}, which does not exist", _PROOF_FIX))
    return found


def _unproven(task: LintTask, source: ChangeSource, changed: list[str], diff: str,
              report: str | None) -> list[Violation]:
    if report is None or "proof" in task.allow:
        return []
    proofs, _ = parse_proofs(report)
    covering = [(set(_proof_files(proof.path, task, source, changed)), proof.spans) for proof in proofs]
    added = added_lines(diff)
    found: list[Violation] = []
    for path in changed:
        if not path.endswith(".py") or is_test_file(path):
            continue
        text = source.head_text(path)
        if not text:
            continue
        for branch in new_branches(text, added.get(path, [])):
            if any(path in files and any(first <= branch.last and last >= branch.first
                                         for first, last in spans)
                   for files, spans in covering):
                continue
            found.append(Violation("unproven-branch", path, branch.first,
                                   f"new {branch.kind} branch has no Proof line", _UNPROVEN_FIX))
    return found


def check_change(task: LintTask, source: ChangeSource, report: str | None = None) -> ChangeResult:
    changed = source.changed()
    outside, auto = split_scope(changed, task.files, task.auto_files)
    violations = [Violation("scope", path, None, "is outside the task's Files", _SCOPE_FIX)
                  for path in outside]
    # An excused scope violation stays a violation too: only main may widen Files.
    excused = scope_excused(report or "", outside)
    ruled = [v for v in violations if v.path in excused]
    diff = source.diff()
    if "tests" not in task.allow:
        violations += lost_tests(count_tests(diff), task.excused)
    if "comments" not in task.allow:
        counts = count_comments(diff)
        losses = lost_comments(counts, task.excused)
        excused = comments_excused(report or "", [v.path for v in losses if v.rule == "lost-comments"])
        ruled += [v for v in losses if v.rule == "lost-comments" and v.path in excused]
        # Judged again without the excused files, as `task.excused` is: their loss leaves the total.
        violations += lost_comments(counts, task.excused | excused)
    duplicates: list[Violation] = []
    hidden: list[Violation] = []
    for path in changed:
        if is_test_file(path) and path.endswith(".py"):
            base_text, head_text = source.base_text(path), source.head_text(path)
            if "tests" not in task.allow:
                duplicates += [Violation("duplicate-test", path, None, f"{test} duplicates {other}",
                                          "remove or change it")
                               for test, other in new_duplicates(base_text, head_text)]
            hidden += [Violation("hidden-test", path, line, f"pytest cannot collect {name}",
                                  "move it to module level or into a test class")
                       for name, line in new_hidden(base_text, head_text)]
    violations += duplicates
    violations += hidden
    new_tests = [p for p in source.added() if matches_test_glob(p)]
    violations += [Violation("uncollected-test", path, None, "is run by no verify command", _COLLECT_FIX)
                   for path in uncollected(new_tests, list(task.test_commands))]
    violations += _proof_violations(task, source, changed, report)
    unproven = _unproven(task, source, changed, diff, report)
    # The loss rules sort by path only; one stable sort by rule order puts every rule's
    # violations together, each group still by path.
    violations.sort(key=lambda v: _RULE_ORDER.index(v.rule))
    ruled.sort(key=lambda v: _RULE_ORDER.index(v.rule))
    return ChangeResult(violations=violations, auto_scope=auto, ruled=ruled,
                        uncommitted=source.uncommitted(), unproven=unproven)
