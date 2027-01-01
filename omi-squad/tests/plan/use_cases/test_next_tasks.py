"""The next use case (plan/use_cases/next_tasks): deps, locks and TASK_KINDS, on real git."""
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from fake_squad import add_account
from helpers import PLUGIN, make_repo, make_root
from omi_squad.entry import wiring
from omi_squad.plan.use_cases.init import init
from omi_squad.plan.use_cases.next_tasks import next_tasks
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from fake_ports import PlanFakeDaemon
import dataclasses

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go"}]}}


class Next(unittest.TestCase):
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

    def _next(self):
        return next_tasks(wiring.plan_ports(self.sq, self.board), self.sq)

    def test_next_respects_deps_and_locks(self):
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()), self.sq, "docs/plans/p.md")
        # Catches: `next` naming a profile, not the level the task runs at (a high-risk task with Level medium: medium).
        extra = self.board.call("add", "task", "Gamma", "--repo", "sandbox/api", "--risk", "high",
                                "--level", "medium")["key"]   # OMI-4
        self.board.move_stage(extra, "ready")
        self.board.call("depend", extra, "OMI-2")
        # OMI-2 and OMI-3 share shared.go: import-plan already made OMI-3 depend on OMI-2.
        self.assertEqual([t["key"] for t in self._next()], ["OMI-2"])
        self.assertEqual(self._next()[0]["level"], "low")   # low risk, no Level
        self.board.move_stage("OMI-2", "done")
        listed = {t["key"]: t["level"] for t in self._next()}
        self.assertEqual(listed, {"OMI-3": "high", extra: "medium"})
        # a lock held by another item hides a task even when its deps are done
        (self.root / "docs" / "plans" / "q.md").write_text(
            "# Q\n\n### Task 1: Holder\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n- Modify: `shared.go`\n",
            encoding="utf-8")
        holder = self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")["created"][-1]
        self.board.lock(holder)
        self.assertEqual([t["key"] for t in self._next()], [extra])

    def test_next_hands_out_task_kinds_only(self):
        # Catches: a plan-level item (epic, nfr, change) set to stage ready handed out to an engineer as a task.
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()), self.sq, "docs/plans/p.md")
        plan_level = [self.board.call("add", kind, f"{kind} item", "--repo", "sandbox/api")["key"]
                      for kind in ("epic", "nfr", "change")]
        for key in plan_level:
            self.board.move_stage(key, "ready")
        self.assertEqual([t["key"] for t in self._next()], ["OMI-2"])

    def test_next_tasks_of_one_plan(self):
        # Catches: `next --plan A` (and `run --wave --plan A`) handing out plan B's ready task,
        # so a wave picks up work from another plan. Need a helper that reaches next_tasks(p, sq, plan).
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()), self.sq, "docs/plans/p.md")
        # A second plan with its own ready task, on a file nothing else touches.
        (self.root / "docs" / "plans" / "q.md").write_text(
            "# Q\n\n### Task 1: Other\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n- Modify: `other.go`\n",
            encoding="utf-8")
        self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/q.md", "--no-review", "test")
        other = self.board.call("list", "--kind", "task")
        other_key = [t["key"] for t in other if t["title"] == "Other"][0]
        self.board.move_stage(other_key, "ready")
        keys = [t["key"] for t in next_tasks(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/p.md")]
        self.assertEqual(keys, ["OMI-2"])   # OMI-3 depends on OMI-2 (shared.go); only plan A's are offered
        keys_q = [t["key"] for t in next_tasks(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/q.md")]
        self.assertEqual(keys_q, [other_key])
        self.assertEqual([t["key"] for t in self._next()], ["OMI-2", other_key])   # no plan: everything ready

    def test_next_plan_task_depending_on_done_other_plan_task(self):
        # Catches (fix-1 F1): `status` built from the plan-filtered items, so a task of plan A
        # depending on a done task of plan B is never offered by `next --plan A`; and (F4) a
        # second board `list` call via tasks_of_plan — next_tasks filters the items it has.
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()), self.sq, "docs/plans/p.md")
        (self.root / "docs" / "plans" / "q.md").write_text(
            "# Q\n\n### Task 1: Other\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n- Modify: `other.go`\n",
            encoding="utf-8")
        self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/q.md", "--no-review", "test")
        other_key = [t["key"] for t in self.board.call("list", "--kind", "task") if t["title"] == "Other"][0]
        self.board.move_status(other_key, "done")
        self.board.call("depend", "OMI-3", other_key)   # plan A's OMI-3 also depends on plan B's done task
        self.board.move_status("OMI-2", "done")         # OMI-3's shared.go dep is done too
        keys = [t["key"] for t in next_tasks(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/p.md")]
        self.assertEqual(keys, ["OMI-3"])

    def test_a_file_a_task_only_runs_does_not_hide_it(self):
        # Catches: `next` treating a `(uses ...)` test the task only runs as a locked edited file.
        (self.root / "docs" / "plans" / "q.md").write_text(
            "# Q\n\n### Task 1: Holder\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n- Modify: `shared.go`\n",
            encoding="utf-8")
        holder = self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")["created"][-1]
        self.board.lock(holder)
        (self.root / "docs" / "plans" / "r.md").write_text(
            "# R\n\n### Task 1: Runner\n\n**Depends:** none · **Risk:** low\n\n**Files:**\n"
            "- Test: `shared.go` (uses a.go)\n\n- [ ] **Step 1: Run it.**\n",
            encoding="utf-8")
        runner = self.board.call("import-plan", "docs/plans/r.md", "--repo", "sandbox/api")["created"][-1]
        self.board.move_stage(runner, "ready")
        self.assertIn(runner, [t["key"] for t in self._next()])

    def test_next_skips_tasks_already_done(self):
        # Catches: a task closed by hand (`move --status done`) left at stage ready still handed out by `next`.
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()), self.sq, "docs/plans/p.md")
        self.board.move_status("OMI-2", "done")
        self.assertEqual([t["key"] for t in self._next()], ["OMI-3"])
        # closing as done also ends the stage (omi-board Task 3); the item must not be handed out again
        self.assertEqual(self.board.show("OMI-2")["status"], "done")

    def _with_list_fields(self, fields_by_key):
        board = self.board

        class Board:
            def call(self, *args):
                data = board.call(*args)
                if args[0] == "list":
                    for item in data:
                        item.update(fields_by_key.get(item["key"], {}))
                return data

        return dataclasses.replace(wiring.plan_ports(self.sq, self.board), board=Board())

    def test_a_group_is_never_listed(self):
        # Catches: a group with a sub-task handed out to an engineer even though its stage is ready.
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()), self.sq, "docs/plans/p.md")
        self.board.call("depend", "OMI-3", "OMI-2", "--remove")
        p = self._with_list_fields({"OMI-2": {"sub_tasks": ["OMI-3"]}})
        self.assertEqual([t["key"] for t in next_tasks(p, self.sq)], ["OMI-3"])

    def test_an_item_that_waits_is_not_listed(self):
        # Catches: `next` ignoring `waits_for`, which holds dependencies the group passes down to its sub-tasks.
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()), self.sq, "docs/plans/p.md")
        p = self._with_list_fields({"OMI-2": {"waits_for": ["OMI-3"]}})
        self.assertEqual([t["key"] for t in next_tasks(p, self.sq)], [])


if __name__ == "__main__":
    unittest.main()
