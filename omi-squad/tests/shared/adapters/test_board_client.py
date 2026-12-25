"""Board client: real omi-board CLI from the dev sibling, one subprocess per call."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_root
from omi_squad.shared.adapters import board_client as board_mod
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.errors import ConfigError, InfraError, SquadError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"


class BoardClientTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws")
        self.board = BoardClient(self.root, SCRIPT)

    def tearDown(self):
        self._tmp.cleanup()

    def test_require_approved_names_where_plans_live(self):
        with self.assertRaises(SquadError) as ctx:
            self.board.require_approved("plan", "docs/plans/gone.md")
        self.assertEqual(str(ctx.exception), "plan docs/plans/gone.md not found on the board: plans must live in "
                                             "docs/plans/ and be imported with omi_board.py import-plan")

    def test_round_trip(self):
        self.assertEqual(self.board.call("add", "task", "T1")["key"], "OMI-1")
        self.assertEqual(self.board.show("OMI-1")["status"], "todo")
        self.board.move_stage("OMI-1", "running")
        self.assertEqual(self.board.show("OMI-1")["status"], "in_progress")
        self.board.assign("OMI-1", "eng-1")
        self.assertEqual(self.board.show("OMI-1")["assignee"], "eng-1")
        events = self.board.call("history", "OMI-1")
        self.assertTrue(events and all(e["actor"] == "squad" for e in events))

    def test_pick_is_one_board_call_with_level(self):
        # Catches: a second `squad-config profile list` call made only to fill the profile's level.
        with mock.patch.object(self.board, "call", return_value={"profile": "engineer", "level": "medium"}) as call:
            self.assertEqual(self.board.pick("engineer")["level"], "medium")
        call.assert_called_once_with("squad-config", "pick", "engineer")

    def test_user_error_is_squad_error(self):
        # Catches: a board error swallowed, or turned into a traceback instead of one readable line.
        with self.assertRaises(SquadError) as ctx:
            self.board.show("OMI-99")
        self.assertTrue(str(ctx.exception).startswith("omi-board:"), str(ctx.exception))

    def test_config_error_is_config_error(self):
        (self.root / ".git").mkdir()
        with self.assertRaises(ConfigError):
            self.board.show("OMI-1")

    def test_busy_retried(self):
        # Catches: a background dispatch failing because another process held the write lock for a moment.
        busy = subprocess.CompletedProcess([], 3, "", "omi-board: database busy, retry")
        ok = subprocess.CompletedProcess([], 0, '{"key": "OMI-1"}', "")
        with mock.patch.object(board_mod.subprocess, "run", side_effect=[busy, busy, ok]) as run, \
                mock.patch.object(board_mod.time, "sleep") as sleep:
            self.assertEqual(self.board.call("add", "task", "T"), {"key": "OMI-1"})
        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_busy_too_long_is_infra(self):
        busy = subprocess.CompletedProcess([], 3, "", "omi-board: database busy, retry")
        with mock.patch.object(board_mod.subprocess, "run", return_value=busy), \
                mock.patch.object(board_mod.time, "sleep"):
            with self.assertRaises(InfraError):
                self.board.call("list")

    def test_queue_next_empty_is_none(self):
        self.assertIsNone(self.board.queue("next"))
        self.board.call("add", "task", "T1")
        self.board.queue("add", "OMI-1")
        self.assertEqual(self.board.queue("next"), {"key": "OMI-1"})
        self.assertIsNone(self.board.queue("next"))   # OMI-1 is merging: busy

    def test_lock_unlock_and_findings(self):
        plan = self.root / "docs" / "plans" / "p.md"
        plan.parent.mkdir(parents=True)
        shutil.copy(FIXTURES / "plan-two-tasks.md", plan)
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.assertEqual(self.board.lock("OMI-2"), ["a.go", "shared.go"])
        with self.assertRaises(SquadError) as ctx:
            self.board.lock("OMI-3")
        self.assertIn("shared.go (OMI-2)", str(ctx.exception))
        self.board.unlock("OMI-2")
        self.board.finding("add", "--repo", "sandbox/api", "--file", "a.go", "--line", "3",
                           "--severity", "nit", "--text", "name")
        self.assertEqual([f["key"] for f in self.board.finding("match", "OMI-2")], ["F-1"])
        self.board.agent_run("OMI-2", slot="eng-1", input_tokens=10, cost=0.5)
        self.assertEqual(self.board.call("agent-run", "list", "OMI-2")["totals"]["cost_usd"], 0.5)

    def test_tasks_of_plan(self):
        plan = self.root / "docs" / "plans" / "p.md"
        plan.parent.mkdir(parents=True)
        shutil.copy(FIXTURES / "plan-two-tasks.md", plan)
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("add", "task", "unrelated")
        self.assertEqual([t["key"] for t in self.board.tasks_of_plan("docs/plans/p.md")], ["OMI-2", "OMI-3"])

    def test_files_add(self):
        # Catches: the squad having no way to add a test/doc file to a task through the board CLI.
        self.board.call("add", "task", "T1")
        added = self.board.files_add("OMI-1", ["omi-board/tests/test_x.py"], "outside Files, auto-added: test or doc")
        self.assertEqual(added, ["omi-board/tests/test_x.py"])
        self.assertIn("omi-board/tests/test_x.py",
                      [f["path"] for f in self.board.show("OMI-1")["files"]])

    def test_files_check_task_becomes_the_task_flag(self):
        # Catches: dispatch rechecking the whole plan because --task was dropped from the argv.
        with mock.patch.object(self.board, "call", return_value={"missing": []}) as call:
            self.assertEqual(self.board.files_check("docs/plans/p.md", "sandbox/api", task=3), [])
        call.assert_called_once_with("files-check", "docs/plans/p.md", "--repo", "sandbox/api", "--task", "3")
        with mock.patch.object(self.board, "call", return_value={"missing": []}) as call:
            self.board.files_check("docs/plans/p.md", "sandbox/api")
        call.assert_called_once_with("files-check", "docs/plans/p.md", "--repo", "sandbox/api")

    def test_default_script_located(self):
        with mock.patch.dict("os.environ", {"OMI_BOARD_DIR": str(SCRIPT.parent.parent)}):
            self.assertEqual(BoardClient(self.root).script, SCRIPT)

    def test_live_beat_argv(self):
        # Catches: the beat argv missing a state, or the states going anywhere but `live beat KEY=STATE`.
        ok = subprocess.CompletedProcess([], 0, '{"states": {}}', "")
        with mock.patch.object(board_mod.subprocess, "run", return_value=ok) as run:
            self.board.live_beat({"OMI-1": "working", "OMI-2": "waiting_slot"})
        argv = run.call_args.args[0]
        pos = argv.index("live")
        self.assertEqual(argv[pos:pos + 4], ["live", "beat", "OMI-1=working", "OMI-2=waiting_slot"])
        self.assertEqual(run.call_args.kwargs.get("timeout"), 10)

    def test_live_clear_argv(self):
        # Catches: the clear argv naming the wrong key or action.
        ok = subprocess.CompletedProcess([], 0, '{"keys": ["OMI-1"]}', "")
        with mock.patch.object(board_mod.subprocess, "run", return_value=ok) as run:
            self.board.live_clear("OMI-1")
        argv = run.call_args.args[0]
        pos = argv.index("live")
        self.assertEqual(argv[pos:pos + 3], ["live", "clear", "OMI-1"])
        self.assertEqual(run.call_args.kwargs.get("timeout"), 10)

    def test_live_beat_one_try_on_exit_3(self):
        # Catches: a sign write busy-retrying (the board busy for a moment slowing the task).
        busy = subprocess.CompletedProcess([], 3, "", "omi-board: database busy, retry")
        with mock.patch.object(board_mod.subprocess, "run", return_value=busy) as run, \
                mock.patch.object(board_mod.time, "sleep") as sleep:
            with self.assertRaises(InfraError):
                self.board.live_beat({"OMI-1": "working"})
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()

    def test_live_clear_one_try_on_exit_3(self):
        busy = subprocess.CompletedProcess([], 3, "", "omi-board: database busy, retry")
        with mock.patch.object(board_mod.subprocess, "run", return_value=busy) as run, \
                mock.patch.object(board_mod.time, "sleep") as sleep:
            with self.assertRaises(InfraError):
                self.board.live_clear("OMI-1")
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()

    def test_live_beat_timeout_is_infra(self):
        # Catches: a hung board hanging the sign thread forever instead of dropping the write.
        with mock.patch.object(board_mod.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["live"], 10)) as run:
            with self.assertRaises(InfraError):
                self.board.live_beat({"OMI-1": "working"})
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs.get("timeout"), 10)

    def test_live_clear_timeout_is_infra(self):
        with mock.patch.object(board_mod.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["live"], 10)) as run:
            with self.assertRaises(InfraError):
                self.board.live_clear("OMI-1")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs.get("timeout"), 10)


if __name__ == "__main__":
    unittest.main()
