"""Hub repos adapter (plan/adapters/hub_repos): push_base, plan_check and the git-backed sync cases, on real git."""
import dataclasses
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path, PurePath
from unittest import mock

import helpers  # noqa: F401
from fake_squad import add_account
from helpers import PLUGIN, git, make_repo, make_root
from omi_squad.entry import wiring
from omi_squad.plan.adapters.hub_repos import HubRepos
from omi_squad.plan.use_cases.init import init
from omi_squad.plan.use_cases.sync import sync
from omi_squad.shared.domain.paths import hub_path
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.adapters.git import Git
from fake_ports import PlanFakeDaemon
from omi_squad.shared.domain.errors import ConfigError, SquadError
from omi_squad.shared.domain.squad import Squad

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go"}]}}


class HubReposAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", SETTING)
        self.host = make_repo(self.root / "sandbox" / "api", {"a.go": "package a\n", "shared.go": "package a\n"})
        self.sq = settings_file.load(self.root)
        self.board = BoardClient(self.root, SCRIPT)
        (self.root / "docs" / "plans").mkdir(parents=True)
        shutil.copy(FIXTURES / "plan-two-tasks.md", self.root / "docs" / "plans" / "p.md")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md", "--no-review", "test")
        add_account(self.root, "A", "tok-A", "--kind", "subscription")

    def tearDown(self):
        self._tmp.cleanup()

    def _init(self):
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()),
             self.sq, "docs/plans/p.md")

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

    def test_push_base_pushes_a_host_commit(self):
        # Catches: a host commit made after init never reaching the hub until the
        # next init, so quality-control (which pushes first) would check a stale sha.
        self._init()
        (self.host / "a.go").write_text("package a // host ahead\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: host ahead")
        self.assertNotEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                            git(self.host, "rev-parse", "develop"))
        HubRepos(self.sq).push_base("sandbox/api")
        self.assertEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))

    def test_push_base_pushes_a_new_tag_without_a_new_commit(self):
        # Catches: push_base pushing only the base branch, so a release tag made on the
        # host after init never reaching the hub until the hub is recreated.
        self._init()
        host_sha = git(self.host, "rev-parse", "develop")
        git(self.host, "tag", "v1")
        HubRepos(self.sq).push_base("sandbox/api")
        hub = hub_path(self.sq, "sandbox/api")
        self.assertEqual(git(hub, "rev-parse", "v1"), git(self.host, "rev-parse", "v1"))
        self.assertEqual(git(hub, "rev-parse", "develop"), host_sha)

    def test_push_base_pushes_a_moved_tag(self):
        # Catches: a tag moved on the host keeping its old sha in the hub (a non-forced
        # tags push would be rejected instead of taking the host's version).
        self._init()
        (self.host / "a.go").write_text("package a // release v1\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: release change")
        git(self.host, "tag", "v1")
        HubRepos(self.sq).push_base("sandbox/api")
        hub = hub_path(self.sq, "sandbox/api")
        self.assertEqual(git(hub, "rev-parse", "v1"), git(self.host, "rev-parse", "v1"))
        # Move the host's tag back and check the hub takes the host's sha.
        git(self.host, "tag", "-f", "v1", "HEAD~1")
        HubRepos(self.sq).push_base("sandbox/api")
        self.assertEqual(git(hub, "rev-parse", "v1"), git(self.host, "rev-parse", "v1"))

    def test_push_base_keeps_a_hub_only_tag(self):
        # Catches: a tags push deleting hub-only tags; the plan's `+refs/tags/*` push has
        # no --delete, so a tag that exists only in the hub must stay.
        self._init()
        hub = hub_path(self.sq, "sandbox/api")
        git(hub, "tag", "hub-only")
        git(self.host, "tag", "v2")
        HubRepos(self.sq).push_base("sandbox/api")
        self.assertEqual(git(hub, "tag", "-l", "hub-only"), "hub-only")
        self.assertEqual(git(hub, "rev-parse", "v2"), git(self.host, "rev-parse", "v2"))

    def test_push_base_without_tags(self):
        # Catches: a host repo without any tag breaking on an empty tags push.
        self._init()
        HubRepos(self.sq).push_base("sandbox/api")
        self.assertEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))

    def test_push_base_hub_ahead_still_raises_sync_advice(self):
        # Catches: a hub ahead of the host misreported as a tag error, or raw git output,
        # instead of the advice to run sync first.
        self._init()
        self.hub_commit({"x.go": "package a\n"})
        git(self.host, "tag", "v3")
        with self.assertRaises(SquadError) as ctx:
            HubRepos(self.sq).push_base("sandbox/api")
        self.assertIn("sandbox/api: hub develop is ahead of the host", str(ctx.exception))
        self.assertIn("run 'omi_squad.py sync' first", str(ctx.exception))

    def test_push_base_tags_error_names_the_tags(self):
        # Catches: a failed tags push turned into the hub-ahead message, or hidden behind
        # raw git output, when the plan says its error is its own SquadError.
        self._init()
        git(self.host, "tag", "rel")
        original = Git.run

        def patched(self, host, *args, **kwargs):
            if any("refs/tags" in a for a in args):
                raise SquadError("tag push boom")
            return original(self, host, *args, **kwargs)
        with mock.patch.object(Git, "run", patched):
            with self.assertRaises(SquadError) as ctx:
                HubRepos(self.sq).push_base("sandbox/api")
        msg = str(ctx.exception)
        self.assertTrue(msg.startswith("sandbox/api: cannot push the tags to the hub: "), msg)

    def test_sync_fast_forward(self):
        self._init()
        sha = self.hub_commit({"x.go": "package a\n"})
        self.assertEqual(sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api"), sha)
        self.assertEqual(git(self.host, "rev-parse", "develop"), sha)
        self.assertTrue((self.host / "x.go").exists())
        git(self.host, "switch", "-q", "-c", "feature")
        sha2 = self.hub_commit({"z.go": "package a\n"}, "feat: second on hub")
        self.assertEqual(sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api"), sha2)
        self.assertEqual(git(self.host, "rev-parse", "develop"), sha2)

    def test_sync_refuses_dirty(self):
        self._init()
        (self.host / "a.go").write_text("package b\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: uncommitted changes; commit or stash them first")

    def test_sync_refuses_non_ff(self):
        self._init()
        self.hub_commit({"x.go": "package a\n"})
        (self.host / "y.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: y")
        with self.assertRaises(SquadError) as ctx:
            sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertIn("cannot fast-forward host develop from the hub", str(ctx.exception))


class PlanCheck(unittest.TestCase):
    """HubRepos.plan_check (was in test_init.py's InitFilesCheck): the architecture plan check
    refused by the adapter itself; tasks are the dicts init would pass it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", SETTING)
        self.host = make_repo(self.root / "sandbox" / "api", {
            "omi-board/scripts/omi_board/items.py": "def effective_level():\n    return 1\n",
            "omi-board/tests/test_x.py": "from omi_board import items\n",
        })
        self.sq = settings_file.load(self.root)
        self.plan = self.root / "docs" / "plans" / "p.md"
        self.plan.parent.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _tasks(self, **kw):
        task = {"key": "OMI-2", "repo": "sandbox/api", "status": "todo", "plan_task_number": 1}
        return [{**task, **kw}]

    def _set_architecture(self, value):
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        if value is None:
            setting["skills"].pop("architecture", None)
        else:
            setting["skills"]["architecture"] = value
        (self.root / ".omi" / "omi-setting.json").write_text(json.dumps(setting), encoding="utf-8")

    def _write_plan(self, body):
        self.plan.write_text(body, encoding="utf-8")

    def _flat_plan(self, architecture):
        self._set_architecture(architecture)
        self._write_plan(
            "# Items Plan\n\n**Goal:** Change items.\n\n---\n\n### Task 1: Items\n\n"
            "**Depends:** none - **Risk:** low\n\n**Files:**\n"
            "- Create: `omi-board/scripts/omi_board/items/helpers.py`\n\n"
            "- [ ] **Step 1: Write the failing test.**\n")

    def test_plan_check_refuses_a_flat_create(self):
        # Catches: plan_check accepting a plan whose Create: file would be flat (outside a layer
        # folder), when skills.architecture is on in the workspace.
        self._flat_plan(True)
        with self.assertRaises(SquadError) as ctx:
            HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks())
        self.assertIn("omi-board/scripts/omi_board/items/helpers.py", str(ctx.exception))

    def test_plan_check_ignores_a_flat_create_when_rules_off(self):
        # Catches: plan_check refusing a flat Create: while skills.architecture is off/absent.
        self._flat_plan(None)
        HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks())

    def test_plan_check_ignores_a_closed_tasks_flat_create(self):
        # Catches (fix-2 F1): a done task's flat Create: refusing, although a closed task never
        # refuses init (check_tests skips it); also covers a repo with all tasks closed.
        self._flat_plan(True)
        self.assertEqual(HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks(status="done")), [])

    def _two_repo_tasks(self):
        return [{"key": "OMI-2", "repo": "sandbox/api", "status": "todo", "plan_task_number": 1},
                {"key": "OMI-3", "repo": "sandbox/web", "status": "todo", "plan_task_number": 2}]

    def test_plan_check_returns_each_warning_once_over_all_repos(self):
        # Catches: a warning being dropped or printed twice when two repos check the same plan.
        self._flat_plan(None)
        done = subprocess.CompletedProcess([], 0, "warning: a\n", "")
        with mock.patch("omi_squad.plan.adapters.hub_repos.subprocess.run", return_value=done) as run:
            self.assertEqual(HubRepos(self.sq).plan_check("docs/plans/p.md", self._two_repo_tasks()), ["a"])
        self.assertEqual(run.call_count, 2)

    def test_plan_check_returns_warnings_in_order_without_the_prefix(self):
        # Catches: warnings losing their order, keeping "warning: ", or mixing in other stdout lines.
        self._flat_plan(None)
        results = [subprocess.CompletedProcess([], 0, "warning: b\nwarning: a\n", ""),
                   subprocess.CompletedProcess([], 0, "warning: a\nwarning: c\narchitecture rules off\n", "")]
        with mock.patch("omi_squad.plan.adapters.hub_repos.subprocess.run", side_effect=results):
            self.assertEqual(HubRepos(self.sq).plan_check("docs/plans/p.md", self._two_repo_tasks()),
                             ["b", "a", "c"])

    def test_plan_check_returns_empty_when_no_stdout(self):
        # Catches: an empty warning list being reported as a warning line.
        self._flat_plan(None)
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch("omi_squad.plan.adapters.hub_repos.subprocess.run", return_value=done):
            self.assertEqual(HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks()), [])

    def test_plan_check_ignores_lines_without_the_warning_prefix(self):
        # Catches: the "architecture rules off" line of a workspace with no settings becoming a warning.
        self._flat_plan(None)
        done = subprocess.CompletedProcess([], 0, "architecture rules off\n", "")
        with mock.patch("omi_squad.plan.adapters.hub_repos.subprocess.run", return_value=done):
            self.assertEqual(HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks()), [])

    def test_plan_check_exit_1_raises_with_stdout(self):
        # Catches: a plan check finding being returned as a warning instead of refusing init.
        self._flat_plan(True)
        done = subprocess.CompletedProcess([], 1, "Task 1: a.go: flat\n", "")
        with mock.patch("omi_squad.plan.adapters.hub_repos.subprocess.run", return_value=done), \
                self.assertRaises(SquadError) as ctx:
            HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks())
        self.assertEqual(str(ctx.exception), "Task 1: a.go: flat")

    def test_plan_check_refuses_an_unmirrored_test(self):
        # Catches: plan_check passing a plan creating an unmirrored test, because plan paths are
        # joined with the task's repo only when the repo reaches omi-check --repo.
        self._set_architecture(True)
        init_py = self.host / "omi-board" / "scripts" / "omi_board" / "__init__.py"
        init_py.parent.mkdir(parents=True, exist_ok=True)
        init_py.write_text("", encoding="utf-8")   # a package is a folder with __init__.py
        self._write_plan(
            "# Items Plan\n\n**Goal:** Change items.\n\n---\n\n### Task 1: Items\n\n"
            "**Depends:** none - **Risk:** low\n\n**Files:**\n"
            "- Create: `omi-board/tests/test_misc.py`\n\n"
            "- [ ] **Step 1: Write the failing test.**\n")
        with self.assertRaises(SquadError) as ctx:
            HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks())
        self.assertIn("omi-board/tests/test_misc.py", str(ctx.exception))

    def test_plan_check_runs_the_lint_script(self):
        # Catches: plan_check routing through the omi-skills wrapper (or a copy of the old check)
        # instead of the located omi-lint plugin's own script.
        self._flat_plan(True)
        done = subprocess.CompletedProcess([], 1, "flat create\n", "")
        with mock.patch("omi_squad.plan.adapters.hub_repos.subprocess.run", return_value=done) as run:
            with self.assertRaises(SquadError):
                HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks())
        argv = run.call_args[0][0]
        self.assertTrue(argv[1].replace("\\", "/").endswith("omi-lint/scripts/omi-check.py"), argv)

    def test_plan_check_without_omi_lint_raises_config_error(self):
        # Catches: init going on (or silently skipping the plan check) with no omi-lint to run,
        # instead of stopping with the install command (ConfigError, exit 2).
        self._flat_plan(True)
        with mock.patch.object(settings_file, "PLUGIN_DIR", Path(self._tmp.name) / "lonely-squad"), \
                mock.patch.dict(os.environ, {"OMI_LINT_DIR": ""}):
            with self.assertRaises(ConfigError) as ctx:
                HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks())
        self.assertIn("omi-lint not found", str(ctx.exception))
        self.assertIn("claude plugin install omi-lint@omi-framework --scope project",
                      str(ctx.exception))

    def test_plan_check_exit_2_reports_failure(self):
        # Catches: a broken omi-check (exit 2, e.g. an unreadable plan) silently passing init.
        self._flat_plan(True)
        done = subprocess.CompletedProcess([], 2, "", "boom: cannot read\n")
        with mock.patch("omi_squad.plan.adapters.hub_repos.subprocess.run", return_value=done), \
                self.assertRaises(SquadError) as ctx:
            HubRepos(self.sq).plan_check("docs/plans/p.md", self._tasks())
        self.assertEqual(str(ctx.exception), "plan check failed: boom: cannot read")

    def test_plan_check_accepts_a_pure_path_root(self):
        # Catches: plan_check file I/O failing when Squad.root is a PurePath (no is_file there).
        self._flat_plan(True)
        sq = Squad(root=PurePath(self._tmp.name) / "ws", base_branch=self.sq.base_branch,
                   max_parallel=self.sq.max_parallel, max_attempts=self.sq.max_attempts,
                   gate_slots=self.sq.gate_slots, profiles=self.sq.profiles, apps=self.sq.apps,
                   label=self.sq.label)
        with self.assertRaises(SquadError) as ctx:
            HubRepos(sq).plan_check("docs/plans/p.md", self._tasks())
        self.assertIn("omi-board/scripts/omi_board/items/helpers.py", str(ctx.exception))
        HubRepos(sq).plan_check("docs/plans/p.md", self._tasks(status="done"))   # closed: no check


if __name__ == "__main__":
    unittest.main()
