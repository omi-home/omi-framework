"""CLI main: the parser's commands, root checks, and errors mapped to one stderr line and an exit code."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import json

from fake_ports import FakeMergeLock
from helpers import make_repo, make_root, run_cli
from omi_squad.agents.domain.report import Outcome
from omi_squad.entry.cli import main
from omi_squad.entry.cli import task_commands
from omi_squad.shared.domain.errors import ConfigError

COMMANDS = {"setup", "status", "up", "init", "next", "sync", "run", "fix", "split", "review-draft", "review-plan",
            "quality-control", "release", "gate", "merge", "collect", "down", "clean"}


class Main(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_parser_has_every_command(self):
        parser = main.build_parser()
        names = {name for action in parser._subparsers._group_actions for name in action.choices}
        self.assertEqual(names, COMMANDS)

    def test_run_plan_needs_wave(self):
        # Catches: `run --plan <p> OMI-2` silently running those keys (the plan ignored), or a
        # wave quietly following another plan; --plan is wave-only and says so.
        root = make_root(self.tmp / "ws")
        code, _, err = run_cli(root, "run", "--plan", "docs/plans/p.md", "OMI-2")
        self.assertEqual(code, 1)
        self.assertIn("--plan needs --wave", err)

    def test_git_root_refused(self):
        repo = make_repo(self.tmp / "repo")
        with self.assertRaises(ConfigError) as ctx:
            main.check_root(repo)
        self.assertIn("is a git repository root", str(ctx.exception))

    def test_cli_exit_code_for_git_root(self):
        repo = make_repo(self.tmp / "repo")
        with mock.patch("sys.stderr"):
            self.assertEqual(main.main(["--root", str(repo)]), 2)

    def test_collect_cut_off_prints_infra(self):
        # Catches: `collect OMI-n` on a cut-off engineer run printing the pipeline-only `cut_off` kind
        # (exit 10) instead of the infra stop (exit 3) it was before the kind existed.
        detail = "output limit: 32000 reasoning + 2 output tokens in one step"
        args = type("A", (), {"key": "OMI-2"})()
        with mock.patch.object(task_commands, "agents_collect",
                               return_value=Outcome("cut_off", detail)), \
                mock.patch.object(task_commands, "BoardClient"), \
                mock.patch.object(task_commands.settings_file, "load", return_value=object()), \
                mock.patch.object(task_commands.wiring, "agents_ports", return_value=object()):
            data, text, code = task_commands._cmd_collect(args, self.tmp)
        self.assertEqual((code, text), (3, f"OMI-2 infra: {detail}"))
        self.assertEqual(json.loads(json.dumps(data)), {"key": "OMI-2", "kind": "infra", "detail": detail})

    def _gate(self, stage):
        """`gate OMI-2` on an item at `stage`: (the `start` of the run it became, whether gate() itself ran)."""
        board = mock.Mock()
        board.queue.return_value = []
        board.show.return_value = {"key": "OMI-2", "stage": stage, "status": "in_progress"}
        args = type("A", (), {"key": "OMI-2"})()
        with mock.patch.object(task_commands, "BoardClient", return_value=board), \
                mock.patch.object(task_commands.settings_file, "load", return_value=object()), \
                mock.patch.object(task_commands, "RunState") as state, \
                mock.patch.object(task_commands.docker_images, "ensure_image"), \
                mock.patch.object(task_commands.wiring, "pipeline_ports"), \
                mock.patch.object(task_commands, "gate", return_value=(True, "", [], None)) as gate, \
                mock.patch.object(task_commands, "_run_out") as run_out:
            state.return_value.load.return_value = {}
            task_commands._cmd_gate(args, self.tmp)
        return run_out.call_args.kwargs["start"], gate.called

    def test_gate_recovers_an_item_a_killed_command_left(self):
        # Catches: `gate` reading the hub branch before the engineer's unpushed commits are on it.
        self.assertEqual(self._gate("running"), ("recover", False))
        self.assertEqual(self._gate("fixing"), ("recover", False))
        self.assertEqual(self._gate("gate"), ("review", True))

    def _held(self, handler, args, stage="gate"):
        """`handler` on OMI-2 at `stage` while another command holds its live lock: (its result, the board, the
        ports, which other parts of the pipeline were called)."""
        board = mock.Mock()
        board.queue.return_value = []
        board.show.return_value = {"key": "OMI-2", "stage": stage, "status": "in_progress"}
        ports = mock.Mock(merge_lock=FakeMergeLock(held={"live-OMI-2"}))
        sq = mock.Mock(profiles={}, root=self.tmp)
        with mock.patch.object(task_commands, "BoardClient", return_value=board), \
                mock.patch.object(task_commands.settings_file, "load", return_value=sq), \
                mock.patch.object(task_commands.docker_images, "ensure_image") as image, \
                mock.patch.object(task_commands.wiring, "pipeline_ports", return_value=ports), \
                mock.patch.object(task_commands, "gate") as gate, \
                mock.patch.object(task_commands.run_use, "run") as run, \
                mock.patch.object(task_commands.run_use, "finish") as finish:
            result = handler(args, self.tmp)
        mocks = {"image": image, "gate": gate, "run": run, "finish": finish}
        return result, board, ports, [name for name, m in mocks.items() if m.called]

    def test_gate_on_an_item_a_live_command_runs_is_refused(self):
        # Catches: `gate` stopping the gate container, or moving the stage, of a live `run`.
        args = type("A", (), {"key": "OMI-2", "json": False})()
        for stage in ("gate", "running"):
            with self.subTest(stage=stage):
                (data, text, _), board, ports, called = self._held(task_commands._cmd_gate, args, stage)
                self.assertEqual(text, "OMI-2 refused: another command is running this item")
                self.assertEqual([s["kind"] for s in data], ["refused"])
                board.move_stage.assert_not_called()
                board.move_status.assert_not_called()
                self.assertEqual(ports.containers.mock_calls, [])
                self.assertFalse(called)
                self.assertIn("live-OMI-2", ports.merge_lock.held)

    def test_a_refused_fix_leaves_the_run_folder_as_it_was(self):
        # Catches: the message of a refused `fix` left as the highest fix-<n>.md, read by a reviewer as main's answer.
        folder = self.tmp / ".omi" / "squad" / "runs" / "OMI-2"
        folder.mkdir(parents=True)
        (folder / "fix-1.md").write_text("one\n", encoding="utf-8")
        (self.tmp / "answer.md").write_text("two\n", encoding="utf-8")
        args = type("A", (), {"key": "OMI-2", "json": False, "profile": None, "retry": False,
                              "file": str(self.tmp / "answer.md")})()
        (_, text, _), _, _, called = self._held(task_commands._cmd_fix, args)
        self.assertEqual(text, "OMI-2 refused: another command is running this item")
        self.assertEqual(called, ["image"])   # built before the lock, so before the refusal
        self.assertEqual([f.name for f in folder.iterdir()], ["fix-1.md"])

    def test_gate_and_fix_refuse_a_group(self):
        # Catches: `gate` or `fix` taking a lock, building an image or copying a message for a group that
        # must never run itself, or for a sub-task of a half done group.
        root = make_root(self.tmp / "ws")
        message = root / "answer.md"
        message.write_text("go on\n", encoding="utf-8")
        items = {
            "OMI-1": {"key": "OMI-1", "kind": "feature", "stage": "ready", "status": "todo", "parent": None},
            "OMI-5": {"key": "OMI-5", "kind": "task", "stage": "ready", "status": "todo",
                      "parent": "OMI-1", "sub_tasks": ["OMI-7", "OMI-8"]},
            "OMI-7": {"key": "OMI-7", "kind": "task", "stage": "ready", "status": "todo", "parent": "OMI-5"},
        }
        board = mock.Mock()
        board.show.side_effect = lambda key: items[key]
        lock = FakeMergeLock()
        ports = mock.Mock(merge_lock=lock)
        with mock.patch.object(task_commands, "BoardClient", return_value=board), \
                mock.patch.object(task_commands.settings_file, "load", return_value=object()), \
                mock.patch.object(task_commands.docker_images, "ensure_image") as image, \
                mock.patch.object(task_commands.wiring, "pipeline_ports", return_value=ports):
            gate_code, gate_out, _ = run_cli(root, "gate", "OMI-5")
            fix_code, fix_out, _ = run_cli(root, "fix", "OMI-5", str(message))
            items["OMI-5"] = dict(items["OMI-5"], stage="waiting", status="blocked")
            sub_gate_code, sub_gate_out, _ = run_cli(root, "gate", "OMI-7")
            sub_fix_code, sub_fix_out, _ = run_cli(root, "fix", "OMI-7", str(message))
        text = "it has sub-tasks: run them instead: OMI-7, OMI-8"
        sub_text = "OMI-5 above it has work of its own: run 'omi_squad.py split OMI-5' first"
        self.assertEqual((gate_code, fix_code, sub_gate_code, sub_fix_code), (10, 10, 10, 10))
        self.assertEqual(gate_out.strip(), f"OMI-5 refused: {text}")
        self.assertEqual(fix_out.strip(), f"OMI-5 refused: {text}")
        self.assertEqual(sub_gate_out.strip(), f"OMI-7 refused: {sub_text}")
        self.assertEqual(sub_fix_out.strip(), f"OMI-7 refused: {sub_text}")
        image.assert_not_called()
        self.assertEqual(lock.calls, [])
        self.assertFalse((root / ".omi" / "squad" / "runs" / "OMI-5" / "fix-1.md").exists())
        self.assertFalse((root / ".omi" / "squad" / "runs" / "OMI-7" / "fix-1.md").exists())

    def test_usage_errors_exit_1(self):
        root = make_root(self.tmp / "ws")
        self.assertEqual(run_cli(root)[0:3:2], (1, "omi-squad: no command; see --help\n"))
        code, _, err = run_cli(root, "nope")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("omi-squad: "), err)

    def test_fix_unknown_profile_is_error(self):
        # Catches: `fix --profile nope` resuming or failing later with a different text than `run --profile`.
        root = make_root(self.tmp / "ws")
        (root / "f.md").write_text("x\n", encoding="utf-8")
        code, _, err = run_cli(root, "fix", "OMI-2", "f.md", "--profile", "nope")
        self.assertEqual(code, 1)
        self.assertIn("unknown profile 'nope'; known: ", err)


if __name__ == "__main__":
    unittest.main()
