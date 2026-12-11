"""Hub bare repos, init, next (deps + locks) and sync back to the host repo, on real git."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_squad import add_account
from helpers import PLUGIN, git, make_repo, make_root, run_cli
from omi_squad import hub
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.errors import InfraError, SquadError

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go"}]}}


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
        self.board.call("doc", "approve", "docs/plans/p.md")
        add_account(self.root, "A", "tok-A", "--kind", "subscription")   # init picks an engineer account
        self._daemon = mock.patch.object(docker_cli, "ensure_daemon")
        self._daemon.start()

    def tearDown(self):
        self._daemon.stop()
        self._tmp.cleanup()

    def hub_commit(self, files, message="feat: on hub"):
        """A commit pushed to hub develop from a scratch clone (as a merged task would)."""
        scratch = Path(self._tmp.name) / f"scratch-{len(message)}-{len(files)}"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(hub.hub_path(self.root, "sandbox/api")),
                        str(scratch)], check=True)
        git(scratch, "config", "user.name", "t"); git(scratch, "config", "user.email", "t@localhost")
        for name, text in files.items():
            (scratch / name).write_text(text, encoding="utf-8")
        git(scratch, "add", "-A"); git(scratch, "commit", "-q", "-m", message); git(scratch, "push", "-q")
        return git(scratch, "rev-parse", "HEAD")

    def test_init_creates_hub_and_marks_ready(self):
        result = hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(result, {"repos": ["sandbox/api"], "ready": ["OMI-2", "OMI-3"]})
        self.assertEqual(hub.hub_path(self.root, "sandbox/api"),
                         self.root / ".omi" / "squad" / "hub" / "sandbox--api.git")
        self.assertEqual(git(hub.hub_path(self.root, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))
        self.assertEqual(self.board.show("OMI-2")["stage"], "ready")
        self.assertIsNone(self.board.show("OMI-1")["stage"])   # the feature item is not a task
        self.board.move_stage("OMI-2", "running")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], [])   # never resets a stage

    def test_init_refuses_draft_plan(self):
        (self.root / "docs" / "plans" / "q.md").write_text("# Q\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/q.md")
        self.assertEqual(str(ctx.exception), "plan not approved: omi_board.py doc approve docs/plans/q.md")
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())

    def test_init_refuses_plan_missing_on_board(self):
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/gone.md")
        self.assertEqual(str(ctx.exception), "plan docs/plans/gone.md not found on the board: plans must live in docs/plans/ "
                         "and be imported with omi_board.py import-plan")

    def test_init_refuses_changed_plan_until_approved_again(self):
        plan = self.root / "docs" / "plans" / "p.md"
        plan.write_text(plan.read_text(encoding="utf-8") + "\nEdited.\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "plan changed since approval: omi_board.py doc diff docs/plans/p.md, "
                                             "then doc approve docs/plans/p.md")
        self.board.call("doc", "approve", "docs/plans/p.md")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], ["OMI-2", "OMI-3"])

    def test_init_refuses_a_task_with_no_repo(self):
        # Catches: a plan starting (develop pushed) when an item imported by an older board has no repo.
        self.board.call("edit", "OMI-2", "--repo", "none")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "init: OMI-2 has no repo; run import-plan docs/plans/p.md --repo <repo>")
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_refuses_a_level_without_an_engineer(self):
        # Catches: a plan starting (develop pushed) when one of its tasks has no engineer profile of its level.
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        self.board.call("edit", "OMI-2", "--level", "low")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs an engineer profile of level low: add one in Settings "
                                             "or 'squad-config profile add ... --level low'")
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_refuses_a_high_risk_without_a_high_reviewer(self):
        # Catches: a high-risk task (Level medium) starting when no reviewer of level high could review it.
        self.assertEqual(self.board.show("OMI-3")["risk"], "high")
        self.board.call("edit", "OMI-3", "--level", "medium")
        self.board.call("squad-config", "profile", "remove", "reviewer")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "Task OMI-3 needs a reviewer profile of level high: add one in "
                                             "Settings or 'squad-config profile add ... --level high'")
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())

    def test_init_refuses_a_medium_risk_without_a_medium_reviewer(self):
        # Catches: a medium-risk task starting when no reviewer of level medium could ever review it.
        self.board.call("edit", "OMI-2", "--risk", "medium", "--level", "low")
        self.board.call("squad-config", "profile", "remove", "reviewer-medium")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "Task OMI-2 needs a reviewer profile of level medium: add one in "
                                             "Settings or 'squad-config profile add ... --level medium'")
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())

    def test_level_stays_explicit_and_low_risk_defaults_to_low(self):
        # Catches: risk overriding an explicit Level, or a low-risk task with no Level not running at low.
        self.assertEqual(self.board.show("OMI-2")["effective_level"], "low")
        self.board.call("edit", "OMI-2", "--risk", "medium", "--level", "high")
        self.assertEqual(self.board.show("OMI-2")["effective_level"], "high")

    def test_init_low_risk_needs_no_reviewer_of_its_level(self):
        # Catches: a low-risk task demanding a reviewer profile.
        self.board.call("squad-config", "profile", "remove", "reviewer-medium")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], ["OMI-2", "OMI-3"])

    def test_init_refuses_without_a_high_reviewer(self):
        # Catches: a plan starting when its closing review-plan (always level high) could never run.
        self.board.call("edit", "OMI-3", "--risk", "medium")   # no task needs the high reviewer itself
        self.board.call("squad-config", "profile", "remove", "reviewer")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "the plan review needs a reviewer profile of level high: add one in "
                                             "Settings or 'squad-config profile add ... --level high'")
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())

    def test_init_refuses_a_profile_that_cannot_run(self):
        # Catches: a plan starting (develop pushed) when its engineer profile's account is disabled.
        self.board.call("squad-config", "account", "edit", "A", "--disable")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertTrue(str(ctx.exception).startswith("cannot run Task OMI-2: "), str(ctx.exception))
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_pushes_new_host_commits(self):
        hub.init(self.sq, self.board, "docs/plans/p.md")
        (self.host / "b.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: b")
        hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(git(hub.hub_path(self.root, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))

    def test_init_refuses_missing_develop(self):
        git(self.host, "branch", "-m", "develop", "main")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception), "sandbox/api: no 'develop' branch; create it from main first")

    def test_push_base_pushes_a_host_commit(self):
        # Catches: a host commit made after init never reaching the hub until the
        # next init, so quality-control (which pushes first) would check a stale sha.
        hub.init(self.sq, self.board, "docs/plans/p.md")
        (self.host / "a.go").write_text("package a // host ahead\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: host ahead")
        self.assertNotEqual(git(hub.hub_path(self.root, "sandbox/api"), "rev-parse", "develop"),
                            git(self.host, "rev-parse", "develop"))
        hub.push_base(self.sq, "sandbox/api")
        self.assertEqual(git(hub.hub_path(self.root, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))

    def test_init_refuses_hub_ahead(self):
        hub.init(self.sq, self.board, "docs/plans/p.md")
        self.hub_commit({"x.go": "package a\n"})
        (self.host / "y.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: y")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertIn("hub develop is ahead of the host; run 'omi_squad.py sync' first", str(ctx.exception))

    def test_init_needs_docker(self):
        self._daemon.stop()
        with mock.patch.object(docker_cli, "run", side_effect=InfraError(docker_cli.DAEMON_DOWN)):
            with self.assertRaises(InfraError):
                hub.init(self.sq, self.board, "docs/plans/p.md")
        self._daemon.start()

    def test_next_respects_deps_and_locks(self):
        hub.init(self.sq, self.board, "docs/plans/p.md")
        # Catches: `next` naming a profile, not the level the task runs at (a high-risk task with Level medium: medium).
        extra = self.board.call("add", "task", "Gamma", "--repo", "sandbox/api", "--risk", "high",
                                "--level", "medium")["key"]   # OMI-4
        self.board.move_stage(extra, "ready")
        self.board.call("depend", extra, "OMI-2")
        # OMI-2 and OMI-3 share shared.go: import-plan already made OMI-3 depend on OMI-2.
        self.assertEqual([t["key"] for t in hub.next_tasks(self.sq, self.board)], ["OMI-2"])
        self.assertEqual(hub.next_tasks(self.sq, self.board)[0]["level"], "low")   # low risk, no Level
        self.board.move_stage("OMI-2", "done")
        listed = {t["key"]: t["level"] for t in hub.next_tasks(self.sq, self.board)}
        self.assertEqual(listed, {"OMI-3": "high", extra: "medium"})
        # a lock held by another item hides a task even when its deps are done
        (self.root / "docs" / "plans" / "q.md").write_text(
            "# Q\n\n### Task 1: Holder\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n- Modify: `shared.go`\n",
            encoding="utf-8")
        holder = self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")["created"][-1]
        self.board.lock(holder)
        self.assertEqual([t["key"] for t in hub.next_tasks(self.sq, self.board)], [extra])

    def test_next_hands_out_task_kinds_only(self):
        # Catches: a plan-level item (epic, nfr, change) set to stage ready handed out to an engineer as a task.
        hub.init(self.sq, self.board, "docs/plans/p.md")
        plan_level = [self.board.call("add", kind, f"{kind} item", "--repo", "sandbox/api")["key"]
                      for kind in ("epic", "nfr", "change")]
        for key in plan_level:
            self.board.move_stage(key, "ready")
        self.assertEqual([t["key"] for t in hub.next_tasks(self.sq, self.board)], ["OMI-2"])

    def test_next_skips_tasks_already_done(self):
        # Catches: a task closed by hand (`move --status done`) left at stage ready still handed out by `next`.
        hub.init(self.sq, self.board, "docs/plans/p.md")
        self.board.move_status("OMI-2", "done")
        self.assertEqual([t["key"] for t in hub.next_tasks(self.sq, self.board)], ["OMI-3"])
        # closing as done also ends the stage (omi-board Task 3); the item must not be handed out again
        self.assertEqual(self.board.show("OMI-2")["status"], "done")

    def test_sync_fast_forward(self):
        hub.init(self.sq, self.board, "docs/plans/p.md")
        sha = self.hub_commit({"x.go": "package a\n"})
        self.assertEqual(hub.sync(self.sq, "sandbox/api"), sha)
        self.assertEqual(git(self.host, "rev-parse", "develop"), sha)
        self.assertTrue((self.host / "x.go").exists())
        git(self.host, "switch", "-q", "-c", "feature")
        sha2 = self.hub_commit({"z.go": "package a\n"}, "feat: second on hub")
        self.assertEqual(hub.sync(self.sq, "sandbox/api"), sha2)
        self.assertEqual(git(self.host, "rev-parse", "develop"), sha2)

    def test_sync_refuses_dirty(self):
        hub.init(self.sq, self.board, "docs/plans/p.md")
        (self.host / "a.go").write_text("package b\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            hub.sync(self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: uncommitted changes; commit or stash them first")

    def test_sync_refuses_non_ff(self):
        hub.init(self.sq, self.board, "docs/plans/p.md")
        self.hub_commit({"x.go": "package a\n"})
        (self.host / "y.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: y")
        with self.assertRaises(SquadError) as ctx:
            hub.sync(self.sq, "sandbox/api")
        self.assertIn("cannot fast-forward host develop from the hub", str(ctx.exception))

    def test_cli_init_next_sync(self):
        with mock.patch("omi_squad.shared.adapters.board_client.locate_plugin", return_value=SCRIPT.parent.parent):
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
        self._daemon = mock.patch.object(docker_cli, "ensure_daemon")
        self._daemon.start()

    def tearDown(self):
        self._daemon.stop()
        self._tmp.cleanup()

    def write_plan(self, extra):
        self.plan.write_text(self.PLAN.format(extra=extra), encoding="utf-8")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md")

    def test_init_refuses_missing_tests_in_files(self):
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(str(ctx.exception).splitlines(), [
            "plan docs/plans/p.md has tests missing from Files:",
            "Task 1: omi-board/tests/test_x.py uses omi-board/scripts/omi_board/items.py: "
            "add it to Files or mark it Unaffected"])
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())   # refused before any push
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_filters_findings_by_repo(self):
        make_repo(self.root / "sandbox" / "web", {"omi-board/tests/test_y.py": "from omi_board import items\n"})
        self.plan.write_text(self.PLAN.format(extra="").rstrip("\n").removesuffix(
            "- [ ] **Step 1: Write the failing test.**").rstrip("\n") + "\n\n"
            "### Task 2: Other\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n"
            "- Modify: `omi-board/scripts/omi_board/other.py`\n", encoding="utf-8")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("edit", "OMI-3", "--repo", "sandbox/web")
        self.board.call("doc", "approve", "docs/plans/p.md")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        # test_y.py (repo web) uses Task 1's module, but Task 1 is in repo api: not reported
        self.assertEqual(str(ctx.exception).splitlines(), [
            "plan docs/plans/p.md has tests missing from Files:",
            "Task 1: omi-board/tests/test_x.py uses omi-board/scripts/omi_board/items.py: "
            "add it to Files or mark it Unaffected"])

    def test_init_ignores_findings_of_done_tasks(self):
        # Catches: `init` refused by a done task's missing Test line.
        self.assertEqual(self.board.show("OMI-2")["status"], "todo")
        self.board.move_status("OMI-2", "done")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], [])

    def test_init_skips_a_cancelled_tasks_findings(self):
        # Catches: `init` refused by a cancelled task's missing Test line.
        self.assertEqual(self.board.show("OMI-2")["status"], "todo")
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(self.board.show("OMI-2")["status"], "cancelled")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], [])

    def test_init_skips_levels_of_a_cancelled_task(self):
        # Catches: `init` refused because a cancelled task's level has no engineer profile, though it never runs.
        self.board.call("edit", "OMI-2", "--level", "low", "--risk", "low")
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        self.assertEqual(self.board.show("OMI-2")["status"], "cancelled")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], [])

    def test_init_skips_risk_of_a_cancelled_task(self):
        # Catches: a cancelled high-risk task still demanding a high reviewer profile in _check_levels.
        self.board.call("edit", "OMI-2", "--level", "low", "--risk", "high")
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.board.call("squad-config", "profile", "remove", "reviewer")
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")   # only the plan review may still refuse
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
        self.board.call("doc", "approve", "docs/plans/p.md")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], ["OMI-2"])

    def test_init_passes_when_marked_unaffected(self):
        self.write_plan("- Unaffected: `omi-board/tests/test_x.py` (fixtures only)\n")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], ["OMI-2"])
        self.assertEqual([f["path"] for f in self.board.show("OMI-2")["files"]],
                         ["omi-board/scripts/omi_board/items.py"])   # Unaffected is never a task file

    def test_init_refuses_plan_creating_flat_file(self):
        # Catches: init starting a plan whose Create: file would be flat (outside a layer folder),
        # when skills.architecture is on in the workspace.
        self._write_flat_plan(True)
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertIn("omi-board/scripts/omi_board/items/helpers.py", str(ctx.exception))
        self.assertFalse(hub.hub_path(self.root, "sandbox/api").exists())   # refused before any push
        self.assertIsNone(self.board.show("OMI-2")["stage"])

    def test_init_ignores_plan_check_when_rules_off(self):
        # Catches: init refusing a flat Create: while skills.architecture is off/absent.
        self._write_flat_plan(None)
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], ["OMI-2"])

    def test_init_ignores_flat_create_of_done_task(self):
        # Catches (fix-2 F1): a done task's flat Create: refusing init, although a closed task
        # never refuses init (_check_tests skips it); also covers a repo with all tasks closed.
        self._write_flat_plan(True)
        self.board.move_status("OMI-2", "done")
        self.assertEqual(hub.init(self.sq, self.board, "docs/plans/p.md")["ready"], [])

    def test_init_refuses_plan_creating_unmirrored_test(self):
        # Catches (fix-1 F1): init passing a plan creating an unmirrored test, because plan paths
        # are joined with the task's repo only when the repo reaches omi-check --repo.
        self._write_unmirrored_plan(True)
        with self.assertRaises(SquadError) as ctx:
            hub.init(self.sq, self.board, "docs/plans/p.md")
        self.assertIn("omi-board/tests/test_misc.py", str(ctx.exception))

    def _write_flat_plan(self, architecture):
        """A plan creating a flat file; architecture True, False or None (=absent) in the workspace setting."""
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        if architecture is None:
            setting["skills"].pop("architecture", None)
        else:
            setting["skills"]["architecture"] = architecture
        (self.root / ".omi" / "omi-setting.json").write_text(json.dumps(setting), encoding="utf-8")
        self.plan.write_text(
            "# Items Plan\n\n**Goal:** Change items.\n\n---\n\n### Task 1: Items\n\n"
            "**Depends:** none - **Risk:** low\n\n**Files:**\n"
            "- Create: `omi-board/scripts/omi_board/items/helpers.py`\n\n"
            "- [ ] **Step 1: Write the failing test.**\n", encoding="utf-8")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md")

    def _write_unmirrored_plan(self, architecture):
        """A plan creating an unmirrored test; architecture True, False or None (=absent)."""
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        if architecture is None:
            setting["skills"].pop("architecture", None)
        else:
            setting["skills"]["architecture"] = architecture
        (self.root / ".omi" / "omi-setting.json").write_text(json.dumps(setting), encoding="utf-8")
        init = self.host / "omi-board" / "scripts" / "omi_board" / "__init__.py"
        init.parent.mkdir(parents=True, exist_ok=True)
        init.write_text("", encoding="utf-8")   # a package is a folder with __init__.py
        self.plan.write_text(
            "# Items Plan\n\n**Goal:** Change items.\n\n---\n\n### Task 1: Items\n\n"
            "**Depends:** none - **Risk:** low\n\n**Files:**\n"
            "- Create: `omi-board/tests/test_misc.py`\n\n"
            "- [ ] **Step 1: Write the failing test.**\n", encoding="utf-8")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md")


if __name__ == "__main__":
    unittest.main()
