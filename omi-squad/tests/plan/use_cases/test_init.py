"""The init use case (plan/use_cases/init): hub creation, ready marking and every refusal, on real git."""
import dataclasses
from datetime import datetime, timedelta, timezone
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from fake_squad import add_account
from helpers import PLUGIN, git, make_repo, make_root, run_cli
from fake_ports import PlanFakeDaemon
from omi_squad.entry import wiring
from omi_squad.plan.use_cases.init import init
from omi_squad.shared.domain.paths import hub_path
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import DirtyHost, InfraError, SquadError
from omi_squad.shared.adapters.docker.cli import DAEMON_DOWN
from omi_squad.shared.adapters.docker.containers import DockerContainers

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go"}]}}
GROUP_PLAN = """# Group Plan

### Task 5: Group

**Depends:** none · **Risk:** medium

**Files:**
- Modify: `a.go`

- [ ] **Step 1: Write the failing test.**

### Task 5.1: First

**Depends:** none · **Risk:** low

**Files:**
- Modify: `a.go`

- [ ] **Step 1: Write the failing test.**

### Task 5.2: Second

**Depends:** none · **Risk:** low

**Files:**
- Modify: `shared.go`

- [ ] **Step 1: Write the failing test.**
"""


class Hub(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", SETTING)
        self.host = make_repo(self.root / "sandbox" / "api", {"a.go": "package a\n", "shared.go": "package a\n"})
        self.sq = settings_file.load(self.root)
        self.board = BoardClient(self.root, SCRIPT)
        (self.root / "docs" / "plans").mkdir(parents=True)
        shutil.copy(FIXTURES / "plan-two-tasks.md", self.root / "docs" / "plans" / "p.md")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")   # OMI-1 feature, OMI-2, OMI-3
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")
        add_account(self.root, "A", "tok-A", "--kind", "subscription")   # init picks an engineer account

    def tearDown(self):
        self._tmp.cleanup()

    def _ports(self, containers=None):
        return dataclasses.replace(wiring.plan_ports(self.sq, self.board),
                                   containers=containers or PlanFakeDaemon())

    def hub_commit(self, files, message="feat: on hub"):
        """A commit pushed to hub develop from a scratch clone (as a merged task would)."""
        scratch = Path(self._tmp.name) / f"scratch-{len(message)}-{len(files)}"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(hub_path(self.sq, "sandbox/api")),
                        str(scratch)], check=True)
        git(scratch, "config", "user.name", "t"); git(scratch, "config", "user.email", "t@localhost")
        for name, text in files.items():
            (scratch / name).write_text(text, encoding="utf-8")
        git(scratch, "add", "-A"); git(scratch, "commit", "-q", "-m", message); git(scratch, "push", "-q")
        return git(scratch, "rev-parse", "HEAD")

    def test_init_creates_hub_and_marks_ready(self):
        setting = self.root / ".omi" / "omi-setting.json"
        setting.write_text(setting.read_text(encoding="utf-8").replace('"apps"', '"architecture": true, "apps"'),
                           encoding="utf-8")
        result = init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(result, {"repos": ["sandbox/api"], "ready": ["OMI-2", "OMI-3"],
                                  "synced": {}, "not_synced": {}, "warnings": []})
        self.assertEqual(hub_path(self.sq, "sandbox/api"),
                         self.root / ".omi" / "squad" / "hub" / "sandbox--api.git")
        self.assertEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))
        self.assertEqual(self.board.show("OMI-2")["stage"], "ready")
        self.assertIsNone(self.board.show("OMI-1")["stage"])   # the feature item is not a task
        self.board.move_stage("OMI-2", "running")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], [])   # never resets a stage
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["synced"], {})   # unchanged: not "synced" again

    def test_init_refuses_draft_plan(self):
        (self.root / "docs" / "plans" / "q.md").write_text("# Q\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/q.md")
        self.assertEqual(str(ctx.exception), "plan not approved: omi_board.py doc approve docs/plans/q.md")
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())

    def test_init_refuses_plan_missing_on_board(self):
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/gone.md")
        self.assertEqual(str(ctx.exception), "plan docs/plans/gone.md not found on the board: plans must live in docs/plans/ "
                         "and be imported with omi_board.py import-plan")

    def test_init_refuses_changed_plan_until_approved_again(self):
        plan = self.root / "docs" / "plans" / "p.md"
        plan.write_text(plan.read_text(encoding="utf-8") + "\nEdited.\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "plan changed since approval: omi_board.py doc diff docs/plans/p.md, "
                                             "then doc approve docs/plans/p.md")
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], ["OMI-2", "OMI-3"])

    def test_init_refuses_a_task_with_no_repo(self):
        # Catches: a plan starting (develop pushed) when an item imported by an older board has no repo.
        self.board.call("edit", "OMI-2", "--repo", "none")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "init: OMI-2 has no repo; run import-plan docs/plans/p.md --repo <repo>")
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_refuses_a_level_without_an_engineer(self):
        # Catches: a plan starting (develop pushed) when one of its tasks has no engineer profile of its level.
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        self.board.call("edit", "OMI-2", "--level", "low")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs an engineer profile of level low: add one in Settings "
                                             "or 'squad-config profile add ... --level low'")
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_refuses_a_high_risk_without_a_high_reviewer(self):
        # Catches: a high-risk task (Level medium) starting when no reviewer of level high could review it.
        self.assertEqual(self.board.show("OMI-3")["risk"], "high")
        self.board.call("edit", "OMI-3", "--level", "medium")
        self.board.call("squad-config", "profile", "remove", "reviewer")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "Task OMI-3 needs a reviewer profile of level high: add one in "
                                             "Settings or 'squad-config profile add ... --level high'")
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())

    def test_init_refuses_a_medium_risk_without_a_medium_reviewer(self):
        # Catches: a medium-risk task starting when no reviewer of level medium could ever review it.
        self.board.call("edit", "OMI-2", "--risk", "medium", "--level", "low")
        self.board.call("squad-config", "profile", "remove", "reviewer-medium")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs a reviewer profile of level medium: add one in "
                                             "Settings or 'squad-config profile add ... --level medium'")
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())

    def test_level_stays_explicit_and_low_risk_defaults_to_low(self):
        # Catches: risk overriding an explicit Level, or a low-risk task with no Level not running at low.
        self.assertEqual(self.board.show("OMI-2")["effective_level"], "low")
        self.board.call("edit", "OMI-2", "--risk", "medium", "--level", "high")
        self.assertEqual(self.board.show("OMI-2")["effective_level"], "high")

    def test_init_low_risk_needs_no_reviewer_of_its_level(self):
        # Catches: a low-risk task demanding a reviewer profile.
        self.board.call("squad-config", "profile", "remove", "reviewer-medium")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], ["OMI-2", "OMI-3"])

    def test_init_refuses_without_a_high_reviewer(self):
        # Catches: a plan starting when its closing review-plan (always level high) could never run.
        self.board.call("edit", "OMI-3", "--risk", "medium")   # no task needs the high reviewer itself
        self.board.call("squad-config", "profile", "remove", "reviewer")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "the plan review needs a reviewer profile of level high: add one in "
                                             "Settings or 'squad-config profile add ... --level high'")
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())

    def test_init_refuses_a_profile_that_cannot_run(self):
        # Catches: a plan starting (develop pushed) when its engineer profile's account is disabled.
        self.board.call("squad-config", "account", "edit", "A", "--disable")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertTrue(str(ctx.exception).startswith("cannot run Task OMI-2: "), str(ctx.exception))
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    @staticmethod
    def _off_now():
        """Local hours off at any hour: <yesterday>-<tomorrow> 00:00-24:00."""
        days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
        today = datetime.now().weekday()
        return f"{days[(today - 1) % 7]}-{days[(today + 1) % 7]} 00:00-24:00"

    def test_init_goes_on_when_the_only_low_engineer_is_in_its_off_hours(self):
        # Catches: init refusing a plan whose only low engineer comes back from its off hours by itself.
        self.board.call("squad-config", "profile", "edit", "engineer-low", "--off-hours", self._off_now())
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], ["OMI-2", "OMI-3"])

    def test_init_refuses_when_the_only_low_engineer_is_off_by_hand(self):
        # Catches: init going on when the only low engineer was turned off by hand inside its off hours.
        self.board.call("squad-config", "profile", "edit", "engineer-low", "--off-hours", self._off_now(),
                        "--disable")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertTrue(str(ctx.exception).startswith("cannot run Task OMI-2: "), str(ctx.exception))
        self.assertIn("engineer-low: off", str(ctx.exception))
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())

    def _record_usage(self, name, utilization, reset_seconds):
        """A five-hour sample of `name` at `utilization` with a reset `reset_seconds` ahead; returns its stamp."""
        reset = int(datetime.now(timezone.utc).timestamp()) + reset_seconds
        line = json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed", "rateLimitType": "five_hour",
            "unifiedWindows": {"five_hour": {"utilization": utilization, "resetsAt": reset, "status": "allowed"}}}})
        self.board.call("squad-config", "account", "usage", name, "--event", "-", stdin=line)
        return datetime.fromtimestamp(reset, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def test_init_goes_on_when_the_subscription_is_at_the_threshold(self):
        # Catches: init refusing a plan whose subscriptions are over quota_stop's threshold and come back by themselves.
        self.board.call("squad-config", "set", "quota_threshold", "70")
        self.board.call("squad-config", "set", "quota_stop", "on")
        self._record_usage("A", 0.75, 3 * 3600)
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], ["OMI-2", "OMI-3"])

    def test_init_refuses_when_a_subscription_at_its_own_limit_is_free_first(self):
        # Catches: init passing by the error of a subscription resting on its own first while another is over
        # the threshold, instead of refusing with its own `resting until`.
        self.board.call("squad-config", "set", "quota_threshold", "70")
        self.board.call("squad-config", "set", "quota_stop", "on")
        add_account(self.root, "B", "tok-B", "--kind", "subscription")
        self._record_usage("B", 0.75, 5 * 3600)
        own = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.board.call("squad-config", "account", "rest", "A", "--until", own, "--error", "usage limit: five_hour")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertIn(f"resting until {own}", str(ctx.exception))
        self.assertNotIn("over the quota threshold", str(ctx.exception))
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())
        self.assertIsNone(self.board.show("OMI-2")["stage"])
        self.board.call("squad-config", "account", "rest", "A", "--until", "none", "--error", "none")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], ["OMI-2", "OMI-3"])

    def test_init_refuses_when_the_off_hours_low_engineer_is_on_a_disabled_account(self):
        # Catches: init going on when the account of an off-hours profile is turned off (Task 4 gives the
        # account's reason first, so the stop must stay a refusal).
        add_account(self.root, "B", "tok-B", "--kind", "subscription")
        self.board.call("squad-config", "profile", "edit", "engineer-low", "--account", "A",
                        "--off-hours", self._off_now())
        self.board.call("squad-config", "account", "edit", "A", "--disable")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertIn("cannot run Task OMI-2:", str(ctx.exception))
        self.assertIn("engineer-low: account off", str(ctx.exception))
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())

    def test_init_pushes_new_host_commits(self):
        init(self._ports(), self.sq, "docs/plans/p.md")
        (self.host / "b.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: b")
        init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))

    def test_init_fast_forwards_a_clean_host(self):
        # Catches: init refused ("hub develop is ahead of the host") by a clean host that is
        # simply behind the hub; init must sync it instead of requiring a manual sync.
        init(self._ports(), self.sq, "docs/plans/p.md")
        sha = self.hub_commit({"x.go": "package a\n"})
        result = init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(result.get("synced"), {"sandbox/api": sha})
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["synced"], {})   # re-run: sha unchanged, not "synced" again
        self.assertEqual(result.get("not_synced"), {})
        self.assertEqual(git(self.host, "rev-parse", "develop"), sha)

    def test_init_dirty_host_reports_not_synced(self):
        # Catches: init dying on an uncommitted host (main must be told, not have init crash),
        # or init going on without naming the repo it could not sync.
        init(self._ports(), self.sq, "docs/plans/p.md")
        (self.host / "a.go").write_text("package a // dirty\n", encoding="utf-8")
        result = init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertIn("sandbox/api", result.get("not_synced", {}))
        self.assertIn("uncommitted changes", result["not_synced"]["sandbox/api"])
        self.assertNotIn("sandbox/api", result.get("synced", {}))

    def test_init_dirty_host_is_not_synced_whatever_the_message_says(self):
        # Catches: init picking the dirty case out by the message text, so a reworded message crashes init (F-146).
        init(self._ports(), self.sq, "docs/plans/p.md")
        with mock.patch("omi_squad.plan.use_cases.init.sync", side_effect=DirtyHost("host is not clean")):
            result = init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(result["not_synced"], {"sandbox/api": "host is not clean"})

    def test_init_dirty_and_behind_host_raises_uncommitted(self):
        # Catches: a dirty, behind-the-hub host getting push_base's "run sync" advice (which
        # would also fail on the uncommitted changes) instead of the uncommitted-changes reason.
        init(self._ports(), self.sq, "docs/plans/p.md")
        self.hub_commit({"x.go": "package a\n"})
        (self.host / "a.go").write_text("package a // dirty\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertIn("uncommitted changes", str(ctx.exception))
        self.assertNotIn("run 'omi_squad.py sync' first", str(ctx.exception))

    def test_init_refuses_missing_develop(self):
        git(self.host, "branch", "-m", "develop", "main")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "sandbox/api: no 'develop' branch; create it from main first")

    def test_a_group_is_not_marked_ready(self):
        # Catches: init marking the group ready or checking its risk, instead of its sub-tasks and the feature.
        (self.root / "docs" / "plans" / "q.md").write_text(GROUP_PLAN, encoding="utf-8")
        feature, group, first, second = self.board.call(
            "import-plan", "docs/plans/q.md", "--repo", "sandbox/api")["created"]
        self.board.call("doc", "approve", "docs/plans/q.md", "--no-review", "test")
        self.board.call("squad-config", "profile", "remove", "reviewer-medium")
        result = init(self._ports(), self.sq, "docs/plans/q.md")
        self.assertEqual(result["ready"], [first, second])
        self.assertIsNone(self.board.show(group)["stage"])
        self.assertEqual(RunState(self.sq).load(feature)["base_sha"],
                         git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"))


    def test_init_refuses_hub_ahead(self):
        # Catches: init silently absorbing a diverged host develop (host has its own commit and the
        # hub moved on) the way it syncs a clean host; a dirty host is reported in not_synced.
        init(self._ports(), self.sq, "docs/plans/p.md")
        self.hub_commit({"x.go": "package a\n"})
        (self.host / "y.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: y")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertIn("cannot fast-forward host develop from the hub", str(ctx.exception))

    def test_init_needs_docker(self):
        class Down:
            def ensure_daemon(self):
                raise InfraError(DAEMON_DOWN)
        with self.assertRaises(InfraError):
            init(self._ports(containers=Down()), self.sq, "docs/plans/p.md")

    def test_init_returns_plan_check_warnings(self):
        with mock.patch("omi_squad.plan.adapters.hub_repos.HubRepos.plan_check", return_value=["a"]):
            result = init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(result["warnings"], ["a"])

    def test_cli_init_prints_plan_check_warnings(self):
        with mock.patch.object(DockerContainers, "ensure_daemon", lambda self: None), \
                mock.patch("omi_squad.shared.adapters.board_client.locate_plugin", return_value=SCRIPT.parent.parent), \
                mock.patch("omi_squad.plan.adapters.hub_repos.HubRepos.plan_check", return_value=["a", "b"]):
            code, out, err = run_cli(self.root, "init", "docs/plans/p.md")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines(), [
            "repos sandbox/api; ready OMI-2, OMI-3",
            "warning: a",
            "warning: b",
        ])

    def test_cli_init_next_sync(self):
        with mock.patch.object(DockerContainers, "ensure_daemon", lambda self: None), \
                mock.patch("omi_squad.shared.adapters.board_client.locate_plugin", return_value=SCRIPT.parent.parent):
            code, out, err = run_cli(self.root, "init", "docs/plans/p.md")
            self.assertEqual(code, 0, err)
            code, out, err = run_cli(self.root, "next")
            self.assertEqual((code, out.split()[:2]), (0, ["OMI-2", "low"]))
            code, out, err = run_cli(self.root, "sync", "--json")
            self.assertEqual(code, 0, err)
            self.assertIn("sandbox/api", out)


class InitFilesCheck(unittest.TestCase):
    """init refuses a plan whose task modifies a module that a test uses but the task's Files do not list."""

    PLAN = """# Items Plan

**Goal:** Change items.

---

### Task 1: Items

**Depends:** none · **Risk:** low

**Files:**
- Modify: `omi-board/scripts/omi_board/items.py`
{extra}
- [ ] **Step 1: Write the failing test.**
"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", SETTING)
        self.host = make_repo(self.root / "sandbox" / "api", {
            "omi-board/scripts/omi_board/items.py": "def effective_level():\n    return 1\n",
            "omi-board/tests/test_x.py": "from omi_board import items\n",
        })
        self.sq = settings_file.load(self.root)
        self.board = BoardClient(self.root, SCRIPT)
        (self.root / "docs" / "plans").mkdir(parents=True)
        self.plan = self.root / "docs" / "plans" / "p.md"
        self.write_plan("")
        add_account(self.root, "A", "tok-A", "--kind", "subscription")

    def tearDown(self):
        self._tmp.cleanup()

    def _ports(self, containers=None):
        return dataclasses.replace(wiring.plan_ports(self.sq, self.board),
                                   containers=containers or PlanFakeDaemon())

    def write_plan(self, extra):
        self.plan.write_text(self.PLAN.format(extra=extra), encoding="utf-8")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")

    def hub_commit(self, files, message="feat: on hub"):
        scratch = Path(self._tmp.name) / f"scratch-{len(message)}-{len(files)}"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(hub_path(self.sq, "sandbox/api")),
                        str(scratch)], check=True)
        git(scratch, "config", "user.name", "t"); git(scratch, "config", "user.email", "t@localhost")
        for name, text in files.items():
            target = scratch / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        git(scratch, "add", "-A"); git(scratch, "commit", "-q", "-m", message); git(scratch, "push", "-q")
        return git(scratch, "rev-parse", "HEAD")

    def test_init_refuses_missing_tests_in_files(self):
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception).splitlines(), [
            "plan docs/plans/p.md has files missing from Files:",
            "Task 1: omi-board/tests/test_x.py uses omi-board/scripts/omi_board/items.py: "
            "add it to Files or mark it Unaffected"])
        self.assertFalse(hub_path(self.sq, "sandbox/api").exists())   # refused before any push
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_filters_findings_by_repo(self):
        make_repo(self.root / "sandbox" / "web", {"omi-board/tests/test_y.py": "from omi_board import items\n"})
        self.plan.write_text(self.PLAN.format(extra="").rstrip("\n").removesuffix(
            "- [ ] **Step 1: Write the failing test.**").rstrip("\n") + "\n\n"
            "### Task 2: Other\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n"
            "- Modify: `omi-board/scripts/omi_board/other.py`\n", encoding="utf-8")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("edit", "OMI-3", "--repo", "sandbox/web")
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        # test_y.py (repo web) uses Task 1's module, but Task 1 is in repo api: not reported
        self.assertEqual(str(ctx.exception).splitlines(), [
            "plan docs/plans/p.md has files missing from Files:",
            "Task 1: omi-board/tests/test_x.py uses omi-board/scripts/omi_board/items.py: "
            "add it to Files or mark it Unaffected"])

    def test_init_ignores_findings_of_done_tasks(self):
        # Catches: `init` refused by a done task's missing Test line.
        self.assertEqual(self.board.show("OMI-2")["status"], "todo")
        self.board.move_status("OMI-2", "done")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], [])

    def _group_plan(self):
        self.plan.write_text(self.PLAN.format(extra="").rstrip("\n").removesuffix(
            "- [ ] **Step 1: Write the failing test.**").rstrip("\n") + "\n\n"
            "### Task 1.1: Part\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n"
            "- Modify: `omi-board/scripts/omi_board/items.py`\n\n"
            "- [ ] **Step 1: Write the failing test.**\n\n"
            "### Task 2: Other\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n"
            "- Modify: `omi-board/scripts/omi_board/items.py`\n", encoding="utf-8")
        part, other = self.board.call(
            "import-plan", "docs/plans/p.md", "--repo", "sandbox/api")["created"]
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")
        return "OMI-2", part, other

    GROUP_FINDING = {"task": 1, "test": "omi-board/tests/test_x.py",
                     "module": "omi-board/scripts/omi_board/items.py",
                     "line": "Task 1: omi-board/tests/test_x.py uses omi-board/scripts/omi_board/items.py"}

    def test_a_done_group_does_not_refuse_init(self):
        # Catches: `init` refused by a group's finding because the group was left out of check_tests' closed set.
        group, part, other = self._group_plan()
        self.board.move_status(part, "done")
        self.assertEqual(self.board.show(group)["status"], "done")
        with mock.patch.object(self.board, "files_check", return_value=[self.GROUP_FINDING]):
            result = init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(result["ready"], [other])

    def test_a_group_finding_is_dropped(self):
        # Catches: `init` refused by a finding on an open group, which has no Files of its own.
        _, part, other = self._group_plan()
        with mock.patch.object(self.board, "files_check", return_value=[self.GROUP_FINDING]):
            result = init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertEqual(set(result["ready"]), {part, other})

    def test_init_skips_a_cancelled_tasks_findings(self):
        # Catches: `init` refused by a cancelled task's missing Test line.
        self.assertEqual(self.board.show("OMI-2")["status"], "todo")
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(self.board.show("OMI-2")["status"], "cancelled")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], [])

    def test_init_skips_levels_of_a_cancelled_task(self):
        # Catches: `init` refused because a cancelled task's level has no engineer profile, though it never runs.
        self.board.call("edit", "OMI-2", "--level", "low", "--risk", "low")
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        self.assertEqual(self.board.show("OMI-2")["status"], "cancelled")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], [])

    def test_init_skips_risk_of_a_cancelled_task(self):
        # Catches: a cancelled high-risk task still demanding a high reviewer profile in check_levels.
        self.board.call("edit", "OMI-2", "--level", "low", "--risk", "high")
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.board.call("squad-config", "profile", "remove", "reviewer")
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")   # only the plan review may still refuse
        self.assertIn("the plan review needs a reviewer profile of level high", str(ctx.exception))
        self.assertNotIn("OMI-2 needs", str(ctx.exception))

    def test_init_with_a_folder_run_step_does_not_crash(self):
        # Catches: `init` crashing with a KeyError on a plan whose Run step runs a whole
        # test folder: the finding `{"task","step","folder"}` has no `module`.
        self.plan.write_text(self.PLAN.format(
            extra="- Test: `omi-board/tests/test_x.py`\n").rstrip("\n").removesuffix(
            "- [ ] **Step 1: Write the failing test.**").rstrip("\n") + "\n\n"
            "- [ ] **Step 2: Run**\n\nRun: `python3 -m pytest -q sandbox/api/tests`\nExpected: FAIL\n",
            encoding="utf-8")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], ["OMI-2"])

    def test_checks_run_after_sync(self):
        # Catches: init checking a stale host (before sync) so a test the hub added that uses the modified
        # module is invisible and the task starts editing a module the test breaks.
        self.write_plan("- Unaffected: `omi-board/tests/test_x.py` (fixtures only)\n")
        init(self._ports(), self.sq, "docs/plans/p.md")
        self.hub_commit({"omi-board/tests/test_new.py": "from omi_board import items\n"})
        with self.assertRaises(SquadError) as ctx:
            init(self._ports(), self.sq, "docs/plans/p.md")
        self.assertIn("omi-board/tests/test_new.py uses omi-board/scripts/omi_board/items.py", str(ctx.exception))

    def test_init_passes_when_marked_unaffected(self):
        self.write_plan("- Unaffected: `omi-board/tests/test_x.py` (fixtures only)\n")
        self.assertEqual(init(self._ports(), self.sq, "docs/plans/p.md")["ready"], ["OMI-2"])
        self.assertEqual([f["path"] for f in self.board.show("OMI-2")["files"]],
                         ["omi-board/scripts/omi_board/items.py"])   # Unaffected is never a task file


if __name__ == "__main__":
    unittest.main()
