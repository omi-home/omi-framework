"""Each linter command that fails is one violation."""
import unittest

import helpers  # noqa: F401

from omi_lint.change.use_cases.run_linters import run_linters
from omi_lint.shared.domain.config import App
from omi_lint.shared.domain.violation import Violation


class FakeShell:
    def __init__(self, codes):
        self.codes, self.calls = codes, []

    def run(self, command, cwd):
        self.calls.append((command, cwd))
        return self.codes.get(command, 0)


API, WEB = App("work/api", "go"), App("work/web", "react")


class RunLinters(unittest.TestCase):
    def test_exit_0_is_clean(self):
        shell = FakeShell({})
        self.assertEqual(run_linters([(API, "lint")], shell), [])
        self.assertEqual(shell.calls, [("lint", "work/api")])

    def test_exit_1_is_one_violation(self):
        self.assertEqual(run_linters([(API, "lint")], FakeShell({"lint": 1})), [
            Violation("linters", "work/api", None, "`lint` exited 1",
                      "run it in work/api and fix what it reports")])

    def test_two_apps_all_run(self):
        shell = FakeShell({"a": 2, "b": 1})
        found = run_linters([(API, "a"), (WEB, "b")], shell)
        self.assertEqual([(v.path, v.problem) for v in found],
                         [("work/api", "`a` exited 2"), ("work/web", "`b` exited 1")])
        self.assertEqual(shell.calls, [("a", "work/api"), ("b", "work/web")])


if __name__ == "__main__":
    unittest.main()
