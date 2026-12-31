"""Board client: real omi-board CLI from the dev sibling, one subprocess per call; and fake_board, its stand-in."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import pytest

import fake_board
from helpers import PLUGIN, make_root
from omi_squad.shared.adapters import board_client as board_mod
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.errors import ConfigError, InfraError, SquadError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"


@pytest.mark.real_board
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

    def test_show_of_a_deleted_item_names_the_date(self):
        # Catches: a deleted key answered as an ordinary item, or its deletion date lost.
        self.board.call("add", "task", "T1")
        self.board.call("move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        self.board.call("delete", "OMI-1", "--reason", "dropped")
        date = self.board.call("list", "--deleted")[0]["deleted_at"][:10]
        with self.assertRaises(SquadError) as ctx:
            self.board.show("OMI-1")
        self.assertEqual(str(ctx.exception), f"unknown item OMI-1 (deleted {date})")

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

    def test_live_beat_with_count_argv(self):
        # Catches: a beat with a count losing its `:<done>/<total>` in the board argv.
        ok = subprocess.CompletedProcess([], 0, '{"states": {}}', "")
        with mock.patch.object(board_mod.subprocess, "run", return_value=ok) as run:
            self.board.live_beat({"OMI-1": ("working", (14, 36)), "OMI-2": "waiting_slot"})
        argv = run.call_args.args[0]
        pos = argv.index("live")
        self.assertEqual(argv[pos:pos + 4], ["live", "beat", "OMI-1=working:14/36", "OMI-2=waiting_slot"])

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


class RunBoardTests(unittest.TestCase):
    """fake_board: the board in this process answers as its script does, and stands in for BoardClient._run."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = make_root(Path(self._tmp.name) / "ws")

    def assert_same(self, code, *argv, stdin=None, script_root=None):
        """Both ways give exit `code` and the same output; `script_root` is the script's root when a call writes."""
        script = subprocess.run([sys.executable, str(SCRIPT), "--root", str(script_root or self.root), *argv],
                                input=stdin, capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        here = fake_board.run_board(["--root", str(self.root), *argv], stdin)
        self.assertEqual(script.returncode, code, script.stderr)
        self.assertEqual((here.returncode, here.stdout, here.stderr),
                         (script.returncode, script.stdout, script.stderr))
        return here

    def test_show_is_the_same(self):
        fake_board.run_board(["--root", str(self.root), "add", "task", "Việc → 1"])
        self.assertIn("Việc → 1", self.assert_same(0, "show", "OMI-1", "--json").stdout)
        self.assert_same(0, "show", "OMI-1")

    def test_unknown_key_is_the_same(self):
        self.assertIn("OMI-99", self.assert_same(1, "show", "OMI-99", "--json").stderr)

    def test_bad_root_is_the_same(self):
        (self.root / ".git").mkdir()
        self.assertTrue(self.assert_same(2, "show", "OMI-1", "--json").stderr.startswith("omi-board: "))

    def test_secret_on_stdin_is_the_same(self):
        other = make_root(Path(self._tmp.name) / "other" / "ws")
        self.assert_same(0, "squad-config", "account", "add", "A", "--kind", "subscription", "--secret", "-",
                         stdin="tok-Á\n", script_root=other)
        shown = self.assert_same(0, "squad-config", "account", "secret", "A", "--json", script_root=other)
        self.assertIn("tok-Á", shown.stdout)

    def test_system_exit_is_its_code(self):
        # Catches: argparse's own exit (--help) ending the test instead of the board call.
        with mock.patch.dict(os.environ, {"COLUMNS": "80"}):   # the help's width: the same with and without a terminal
            self.assertIn("omi-board", self.assert_same(0, "--help").stdout)
        for raised, code, err in ((SystemExit(4), 4, ""), (SystemExit(), 0, ""), (SystemExit("no"), 1, "no\n")):
            with self.subTest(raised=raised), mock.patch.object(fake_board.board_cli, "main", side_effect=raised):
                result = fake_board.run_board([])
                self.assertEqual((result.returncode, result.stderr), (code, err))

    def test_unexpected_exception_is_code_1_with_its_traceback(self):
        before = sys.stdin, sys.stdout, sys.stderr
        with mock.patch.object(fake_board.board_cli, "main", side_effect=KeyError("boom")):
            result = fake_board.run_board([])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Traceback", result.stderr)
        self.assertIn("KeyError: 'boom'", result.stderr)
        self.assertEqual((sys.stdin, sys.stdout, sys.stderr), before)

    def test_other_threads_keep_their_stdout(self):
        # Catches: a stop line another pipeline thread prints during a board call landing in the board's JSON.
        def main(_argv):
            other = threading.Thread(target=print, args=("stop line",))
            other.start()
            other.join()
            print("board")
            return 0
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(fake_board.board_cli, "main", main):
            result = fake_board.run_board([])
        self.assertEqual((result.stdout, out.getvalue()), ("board\n", "stop line\n"))

    def test_a_redirect_opened_during_a_call_stays(self):
        # Catches: the end of a sign's board call taking away the stdout run_cli redirected meanwhile, or the
        # stream that redirect puts back still writing into the finished call.
        out, inner = io.StringIO(), io.StringIO()
        redirect = contextlib.redirect_stdout(inner)
        with contextlib.redirect_stdout(out):
            with mock.patch.object(fake_board.board_cli, "main", lambda _argv: redirect.__enter__() and 0):
                fake_board.run_board([])
            print("during")
            redirect.__exit__(None, None, None)
            print("after")
        self.assertEqual((inner.getvalue(), out.getvalue()), ("during\n", "after\n"))

    def test_one_call_at_a_time(self):
        # Catches: two threads' calls inside the board together, one restoring the other's streams.
        active, most = [], []

        def main(argv):
            active.append(1)
            most.append(len(active))
            threading.Event().wait(0.02)
            print(argv[0])
            active.pop()
            return 0
        results = {}
        with mock.patch.object(fake_board.board_cli, "main", main):
            threads = [threading.Thread(target=lambda n=n: results.update({n: fake_board.run_board([n]).stdout}))
                       for n in "abcd"]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(max(most), 1)
        self.assertEqual(results, {n: f"{n}\n" for n in "abcd"})

    def test_client_of_this_checkout_starts_no_process(self):
        # Catches: the conftest fixture gone, so every board call of the suite is a new Python again.
        with mock.patch.object(board_mod.subprocess, "run", side_effect=AssertionError("a process started")):
            self.assertEqual(BoardClient(self.root, SCRIPT).call("add", "task", "T1")["key"], "OMI-1")
        history = BoardClient(self.root, SCRIPT).call("history", "OMI-1")
        self.assertEqual({event["actor"] for event in history}, {"squad"})

    def test_another_script_starts_a_process(self):
        # Catches: a test's own board script answered by the board of this checkout.
        script = Path(self._tmp.name) / "omi_board.py"
        script.write_text("import json, os\nprint(json.dumps({'pid': os.getpid()}))\n", encoding="utf-8")
        self.assertNotEqual(BoardClient(self.root, script).call("show", "OMI-1")["pid"], os.getpid())


if __name__ == "__main__":
    unittest.main()
