"""Plan init checks with fake ports (plan/domain/checks): levels, repos, and missing tests in Files."""
import unittest

import helpers  # noqa: F401
from fake_ports import plan_fake_ports
from omi_squad.plan.domain.checks import _check_levels, _check_repos, _check_tests
from omi_squad.shared.domain.errors import SquadError


def task(key="OMI-2", status="todo", level="low", risk="low", repo="sandbox/api", files=(), number=1):
    return {"key": key, "status": status, "effective_level": level, "risk": risk, "repo": repo,
            "plan_task_number": number, "files": [{"path": p} for p in files]}


FULL = [{"role": "engineer", "level": "low"}, {"role": "engineer", "level": "medium"},
        {"role": "engineer", "level": "high"}, {"role": "reviewer", "level": "low"},
        {"role": "reviewer", "level": "medium"}, {"role": "reviewer", "level": "high"}]


class CheckLevels(unittest.TestCase):
    def test_every_open_task_level_and_risk_has_a_profile(self):
        ports = plan_fake_ports(profiles=FULL)
        _check_levels(ports, [task(level="low"), task("OMI-3", level="medium", risk="high")])

    def test_missing_engineer_is_refused(self):
        # Catches: a plan starting when one of its tasks has no engineer profile of its level.
        ports = plan_fake_ports(profiles=[p for p in FULL if not (p["role"] == "engineer" and p["level"] == "low")])
        with self.assertRaises(SquadError) as ctx:
            _check_levels(ports, [task(level="low")])
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs an engineer profile of level low: add one in Settings "
                                             "or 'squad-config profile add ... --level low'")

    def test_missing_medium_reviewer_is_refused(self):
        ports = plan_fake_ports(profiles=[p for p in FULL if not (p["role"] == "reviewer" and p["level"] == "medium")])
        with self.assertRaises(SquadError) as ctx:
            _check_levels(ports, [task(risk="medium", level="low")])
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs a reviewer profile of level medium: add one in "
                                             "Settings or 'squad-config profile add ... --level medium'")

    def test_low_risk_needs_no_reviewer_of_its_level(self):
        ports = plan_fake_ports(profiles=[p for p in FULL if not (p["role"] == "reviewer" and p["level"] == "low")])
        _check_levels(ports, [task(risk="low")])

    def test_missing_high_reviewer_is_refused_for_plan_review(self):
        ports = plan_fake_ports(profiles=[p for p in FULL if not (p["role"] == "reviewer" and p["level"] == "high")])
        with self.assertRaises(SquadError) as ctx:
            _check_levels(ports, [task(risk="medium")])
        self.assertEqual(str(ctx.exception), "the plan review needs a reviewer profile of level high: add one in "
                                             "Settings or 'squad-config profile add ... --level high'")

    def test_done_and_cancelled_are_skipped(self):
        ports = plan_fake_ports(profiles=[p for p in FULL
                                          if not (p["role"] == "engineer" and p["level"] == "low")])
        _check_levels(ports, [task(status="done"), task("OMI-3", status="cancelled")])

    def test_profile_that_cannot_run_is_refused(self):
        # Catches: a plan starting when its engineer profile's account is disabled.
        from omi_squad.shared.domain.errors import SquadError as SE
        ports = plan_fake_ports(profiles=FULL, pick_errors={("engineer", "low"): SE("quota: no engineer of level low can run")})
        with self.assertRaises(SquadError) as ctx:
            _check_levels(ports, [task()])
        self.assertTrue(str(ctx.exception).startswith("cannot run Task OMI-2: "), str(ctx.exception))


class CheckRepos(unittest.TestCase):
    def test_task_without_repo_is_refused(self):
        with self.assertRaises(SquadError) as ctx:
            _check_repos([task(repo=None)], "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "init: OMI-2 has no repo; run import-plan docs/plans/p.md --repo <repo>")


class CheckTests(unittest.TestCase):
    def test_missing_test_in_files_is_refused(self):
        findings = [{"task": 1, "module": "a.py", "line": "Task 1: t.py uses a.py: add it to Files or mark it Unaffected"}]
        ports = plan_fake_ports(files_checks={"sandbox/api": findings})
        with self.assertRaises(SquadError) as ctx:
            _check_tests(ports, "docs/plans/p.md", [task(files=("a.py",))])
        self.assertEqual(str(ctx.exception).splitlines(),
                         ["plan docs/plans/p.md has tests missing from Files:", findings[0]["line"]])

    def test_done_task_findings_are_skipped(self):
        findings = [{"task": 1, "module": "a.py", "line": "Task 1: t.py uses a.py"}]
        ports = plan_fake_ports(files_checks={"sandbox/api": findings})
        _check_tests(ports, "docs/plans/p.md", [task(status="done", files=("a.py",))])

    def test_folder_run_findings_without_module_are_ignored(self):
        # Catches: init crashing on a finding without a `module` key (a Run step over a folder).
        findings = [{"task": 1, "step": "Run", "folder": "tests"}]
        ports = plan_fake_ports(files_checks={"sandbox/api": findings})
        _check_tests(ports, "docs/plans/p.md", [task(files=("a.py",))])


if __name__ == "__main__":
    unittest.main()
