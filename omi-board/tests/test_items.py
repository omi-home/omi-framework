"""omi_board.items via the CLI: keys, fields, stage-derived status, history, filters, concurrent adds."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPT, make_root, run_cli, run_cli_json


class Items(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_add_show_and_keys_never_reused(self):
        self.assertEqual(run_cli_json(self.root, "add", "task", "First")["key"], "OMI-1")
        self.assertEqual(run_cli_json(self.root, "add", "bug", "Second", "--priority", "p1")["key"], "OMI-2")
        shown = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual((shown["kind"], shown["status"], shown["stage"], shown["priority"]), ("bug", "todo", None, "p1"))

    def test_stage_sets_status_and_events(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "gate", "--actor", "squad")
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["stage"], item["status"]), ("gate", "in_review"))
        fields = [(e["field"], e["old"], e["new"], e["actor"]) for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertIn(("stage", None, "gate", "squad"), fields)
        self.assertIn(("status", "todo", "in_review", "squad"), fields)

    def test_blocked_keeps_stage(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "running")
        run_cli(self.root, "move", "OMI-1", "--status", "blocked")
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["stage"], item["status"]), ("running", "blocked"))

    def test_bad_values_exit_1(self):
        run_cli(self.root, "add", "task", "T")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "doing")[0], 1)
        self.assertEqual(run_cli(self.root, "show", "OMI-9")[0], 1)
        self.assertEqual(run_cli(self.root, "add", "epic", "x")[0], 1)
        # Catches (review 4): an empty --status taken as "no status" and clearing the stage.
        run_cli(self.root, "move", "OMI-1", "--stage", "running")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "")[0], 1)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["stage"], "running")

    def test_busy_database_exit_3_one_line(self):
        # Catches (review 3): a lock held past busy_timeout printing a traceback with exit 1, like a user error.
        run_cli(self.root, "add", "task", "T")
        holder = sqlite3.connect(self.root / ".omi/board/board.db", isolation_level=None)
        holder.execute("BEGIN IMMEDIATE")
        try:
            proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), "add", "task", "x"],
                                  capture_output=True, text=True, timeout=60)
        finally:
            holder.execute("ROLLBACK"); holder.close()
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(proc.stderr.strip().splitlines(), [proc.stderr.strip()])
        self.assertIn("omi-board: database busy", proc.stderr)

    def test_edit_logs_only_changes_and_parent(self):
        run_cli(self.root, "add", "feature", "F"); run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "edit", "OMI-2", "--title", "T", "--risk", "high", "--parent", "OMI-1")
        item = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual((item["risk"], item["parent"]), ("high", "OMI-1"))
        fields = [e["field"] for e in run_cli_json(self.root, "history", "OMI-2")]
        self.assertEqual(fields, ["created", "risk", "parent"])     # title unchanged: no event
        self.assertEqual(run_cli(self.root, "edit", "OMI-2", "--parent", "OMI-2")[0], 1)

    def test_list_filters(self):
        run_cli(self.root, "add", "task", "A", "--repo", "sandbox/api"); run_cli(self.root, "add", "bug", "B")
        run_cli(self.root, "assign", "OMI-2", "eng-1")
        self.assertEqual([i["key"] for i in run_cli_json(self.root, "list", "--kind", "bug", "--assignee", "eng-1")], ["OMI-2"])
        self.assertEqual([i["key"] for i in run_cli_json(self.root, "list", "--repo", "sandbox/api")], ["OMI-1"])
        code, out, _ = run_cli(self.root, "list")
        self.assertEqual(code, 0); self.assertIn("OMI-2", out); self.assertIn("todo", out)

    def test_piped_json_is_utf8(self):
        # Catches: Windows piping stdout as cp1252, so a title with "→" or Vietnamese crashes `--json` for squad.
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        title = "Sửa lỗi → đăng nhập"
        run_cli(self.root, "add", "task", title)
        for args in (["show", "OMI-1", "--json"], ["list"]):
            proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), *args],
                                  capture_output=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            self.assertIn(title, proc.stdout.decode("utf-8"))

    def test_concurrent_adds(self):                     # Review Focus 1
        # Catches: two background dispatches getting the same number or "database is locked".
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "--root", str(self.root), "add", "task", f"t{i}", "--json"],
                                  stdout=subprocess.PIPE, text=True) for i in range(8)]
        keys = [json.loads(p.communicate(timeout=60)[0])["key"] for p in procs]
        self.assertEqual(sorted(keys, key=lambda k: int(k.split("-")[1])), [f"OMI-{i}" for i in range(1, 9)])


if __name__ == "__main__":
    unittest.main()
