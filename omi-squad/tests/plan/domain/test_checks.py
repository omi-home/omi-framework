"""Plan init checks (plan/domain/checks): pure decisions over profiles, pick errors and findings."""
import unittest

import helpers  # noqa: F401
from omi_squad.plan.domain.checks import check_levels, check_repos, check_tests, needed_picks
from omi_squad.shared.domain.errors import SquadError


def task(key="OMI-2", status="todo", level="low", risk="low", repo="sandbox/api", files=(), number=1):
    return {"key": key, "status": status, "effective_level": level, "risk": risk, "repo": repo,
            "plan_task_number": number, "files": [{"path": p} for p in files]}


FULL = [{"role": "engineer", "level": "low"}, {"role": "engineer", "level": "medium"},
        {"role": "engineer", "level": "high"}, {"role": "reviewer", "level": "low"},
        {"role": "reviewer", "level": "medium"}, {"role": "reviewer", "level": "high"}]


def without(role, level):
    return [p for p in FULL if not (p["role"] == role and p["level"] == level)]


class CheckLevels(unittest.TestCase):
    def test_every_open_task_level_and_risk_has_a_profile(self):
        check_levels(FULL, {}, [task(level="low"), task("OMI-3", level="medium", risk="high")])

    def test_missing_engineer_is_refused(self):
        # Catches: a plan starting when one of its tasks has no engineer profile of its level.
        with self.assertRaises(SquadError) as ctx:
            check_levels(without("engineer", "low"), {}, [task(level="low")])
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs an engineer profile of level low: add one in Settings "
                                             "or 'squad-config profile add ... --level low'")

    def test_missing_medium_reviewer_is_refused(self):
        with self.assertRaises(SquadError) as ctx:
            check_levels(without("reviewer", "medium"), {}, [task(risk="medium", level="low")])
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs a reviewer profile of level medium: add one in "
                                             "Settings or 'squad-config profile add ... --level medium'")

    def test_low_risk_needs_no_reviewer_of_its_level(self):
        check_levels(without("reviewer", "low"), {}, [task(risk="low")])

    def test_missing_high_reviewer_is_refused_for_plan_review(self):
        with self.assertRaises(SquadError) as ctx:
            check_levels(without("reviewer", "high"), {}, [task(risk="medium")])
        self.assertEqual(str(ctx.exception), "the plan review needs a reviewer profile of level high: add one in "
                                             "Settings or 'squad-config profile add ... --level high'")

    def test_done_and_cancelled_are_skipped(self):
        check_levels(without("engineer", "low"), {}, [task(status="done"), task("OMI-3", status="cancelled")])

    def test_profile_that_cannot_run_is_refused(self):
        # Catches: a plan starting when its engineer profile's account is disabled.
        errors = {("engineer", "low"): "quota: no engineer of level low can run"}
        with self.assertRaises(SquadError) as ctx:
            check_levels(FULL, errors, [task()])
        self.assertTrue(str(ctx.exception).startswith("cannot run Task OMI-2: "), str(ctx.exception))


class NeededPicks(unittest.TestCase):
    def test_open_tasks_and_plan_review(self):
        # Catches: a needed pick missing its refusal prefix, or a closed task demanding a pick.
        needed = needed_picks([task(level="low"), task("OMI-3", level="medium", risk="high"),
                               task("OMI-4", status="done", level="high", risk="high")])
        self.assertEqual(needed, {("engineer", "low"): "cannot run Task OMI-2",
                                  ("engineer", "medium"): "cannot run Task OMI-3",
                                  ("reviewer", "high"): "cannot run Task OMI-3"})

    def test_plan_review_pick_always_needed(self):
        self.assertEqual(needed_picks([]), {("reviewer", "high"): "cannot run the plan review"})

    def test_first_task_names_the_prefix(self):
        needed = needed_picks([task("OMI-2", risk="medium"), task("OMI-3", risk="medium")])
        self.assertEqual(needed[("reviewer", "medium")], "cannot run Task OMI-2")


class CheckRepos(unittest.TestCase):
    def test_task_without_repo_is_refused(self):
        with self.assertRaises(SquadError) as ctx:
            check_repos([task(repo=None)], "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "init: OMI-2 has no repo; run import-plan docs/plans/p.md --repo <repo>")


class CheckTests(unittest.TestCase):
    def test_missing_test_in_files_is_refused(self):
        findings = [{"task": 1, "module": "a.py", "line": "Task 1: t.py uses a.py: add it to Files or mark it Unaffected"}]
        with self.assertRaises(SquadError) as ctx:
            check_tests({"sandbox/api": findings}, "docs/plans/p.md", [task(files=("a.py",))])
        self.assertEqual(str(ctx.exception).splitlines(),
                         ["plan docs/plans/p.md has tests missing from Files:", findings[0]["line"]])

    def test_done_task_findings_are_skipped(self):
        findings = [{"task": 1, "module": "a.py", "line": "Task 1: t.py uses a.py"}]
        check_tests({"sandbox/api": findings}, "docs/plans/p.md", [task(status="done", files=("a.py",))])

    def test_folder_run_findings_without_module_are_ignored(self):
        # Catches: init crashing on a finding without a `module` key (a Run step over a folder).
        findings = [{"task": 1, "step": "Run", "folder": "tests"}]
        check_tests({"sandbox/api": findings}, "docs/plans/p.md", [task(files=("a.py",))])


if __name__ == "__main__":
    unittest.main()
