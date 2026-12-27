"""Judge a committed change against its task: scope, losses, duplicates, collection.

Violations come out in the rule order of the Global Constraints. `allow` turns rules off
(`tests` silences the lost-test and duplicate rules, `comments` the lost-comment rules);
`hidden-test` is never silenced, because pytest would never run such a test."""
from dataclasses import dataclass, field

from omi_lint.change.domain.collected import uncollected
from omi_lint.change.domain.diff_counts import count_comments, count_tests, is_test_file, matches_test_glob
from omi_lint.change.domain.loss_rules import lost_comments, lost_tests
from omi_lint.change.domain.python_tests import new_duplicates, new_hidden
from omi_lint.change.domain.scope import split_scope
from omi_lint.change.domain.task_file import LintTask
from omi_lint.change.ports import ChangeSource
from omi_lint.shared.domain.violation import Violation

_SCOPE_FIX = 'undo the change, or name the path in a "Ruling:" line of the report with the reason'
_COLLECT_FIX = "main adds it to a verify command in .omi/omi-setting.json"
_RULE_ORDER = ("scope", "lost-tests", "lost-asserts", "lost-comments", "lost-shortcuts",
               "duplicate-test", "hidden-test", "uncollected-test")


@dataclass
class ChangeResult:
    violations: list[Violation] = field(default_factory=list)
    auto_scope: list[str] = field(default_factory=list)
    uncommitted: int = 0


def check_change(task: LintTask, source: ChangeSource) -> ChangeResult:
    changed = source.changed()
    outside, auto = split_scope(changed, task.files, task.auto_files)
    violations = [Violation("scope", path, None, "is outside the task's Files", _SCOPE_FIX)
                  for path in outside]
    diff = source.diff()
    if "tests" not in task.allow:
        violations += lost_tests(count_tests(diff), task.excused)
    if "comments" not in task.allow:
        violations += lost_comments(count_comments(diff), task.excused)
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
    # The loss rules sort by path only; one stable sort by rule order puts every rule's
    # violations together, each group still by path.
    violations.sort(key=lambda v: _RULE_ORDER.index(v.rule))
    return ChangeResult(violations=violations, auto_scope=auto, uncommitted=source.uncommitted())
