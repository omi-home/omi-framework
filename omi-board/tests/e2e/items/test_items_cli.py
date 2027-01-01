"""omi_board.items via the CLI: keys, fields, stage-derived status, history, filters, concurrent adds."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import SCRIPT, make_root, run_cli, run_cli_json
from omi_board.entry import wiring
from omi_board.items.domain.catalog import effective_level
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, open_readonly, transaction
from omi_board.shared.domain.errors import BoardError
from omi_board.views.use_cases.snapshot import snapshot

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "plan.md"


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

    def test_waiting_stage_keeps_status_and_records_history(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "merging")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--stage", "waiting", "--actor", "squad")[0], 0)
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["stage"], item["status"]), ("waiting", "in_review"))
        fields = [(e["field"], e["old"], e["new"], e["actor"]) for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertIn(("stage", "merging", "waiting", "squad"), fields)
        self.assertEqual([f for f in fields if f[0] == "status" and f[3] == "squad"], [])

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
        self.assertEqual(run_cli(self.root, "add", "story", "x")[0], 1)
        # Catches (review 4): an empty --status taken as "no status" and clearing the stage.
        run_cli(self.root, "move", "OMI-1", "--stage", "running")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "")[0], 1)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["stage"], "running")

    def test_status_done_ends_stage_and_releases_locks(self):
        # Catches: closing by status alone leaving stage ready (still listed by `next`) and locks held.
        plan = self.root / "plan.md"
        shutil.copy(FIXTURE, plan)
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")
        run_cli(self.root, "move", "OMI-2", "--stage", "ready")
        run_cli(self.root, "lock", "OMI-2")
        self.assertEqual({l["path"] for l in run_cli_json(self.root, "locks")}, {"a.py", "b.py"})
        self.assertEqual(run_cli(self.root, "move", "OMI-2", "--status", "done", "--actor", "main")[0], 0)
        item = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))
        self.assertEqual(run_cli_json(self.root, "locks"), [])
        fields = [(e["field"], e["old"], e["new"], e["actor"]) for e in run_cli_json(self.root, "history", "OMI-2")]
        self.assertIn(("status", "todo", "done", "main"), fields)
        self.assertIn(("stage", "ready", "done", "main"), fields)
        self.assertIn(("lock", "a.py, b.py", None, "main"), fields)

    def test_status_done_keeps_null_stage(self):
        # Catches: inventing a stage on a plain item closed as done.
        run_cli(self.root, "add", "task", "T")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "done")[0], 0)
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["status"], item["stage"]), ("done", None))

    def test_stage_done_releases_locks(self):
        # Catches: the merge path (stage done) keeping the item's locks when unlock was skipped.
        plan = self.root / "plan.md"
        shutil.copy(FIXTURE, plan)
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")
        run_cli(self.root, "lock", "OMI-2")
        self.assertEqual(run_cli(self.root, "move", "OMI-2", "--stage", "done", "--actor", "squad")[0], 0)
        item = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))
        self.assertEqual(run_cli_json(self.root, "locks"), [])
        fields = [(e["field"], e["old"], e["new"], e["actor"]) for e in run_cli_json(self.root, "history", "OMI-2")]
        self.assertIn(("lock", "a.py, b.py", None, "squad"), fields)

    def test_done_refused_while_squad_works_on_it(self):
        # Catches: hand-closing a running task as done: its locks freed for `next` while _finish then
        # cleans its containers under the live pipeline (review-plan OMI-242 finding 4).
        run_cli(self.root, "add", "task", "T")
        for stage in ("running", "fixing", "gate", "review", "merging"):
            run_cli(self.root, "move", "OMI-1", "--stage", stage)
            code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "done")
            self.assertEqual(code, 1, stage)
            self.assertIn(f"OMI-1: cannot set done while the squad works on it (stage {stage}); wait for it to stop", err)
            self.assertNotEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "done")

    def test_done_with_reason_refused_while_squad_works(self):
        # Catches: the cancel-reason check pre-empting the hand-done guard, so `--status done --reason x`
        # on a working item reports the reason rule instead of the squad-at-work refusal.
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "running")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "done", "--reason", "x")
        self.assertEqual(code, 1)
        self.assertIn("OMI-1: cannot set done while the squad works on it (stage running); wait for it to stop", err)
        self.assertNotIn("a cancel reason needs --status cancelled", err)
        self.assertNotEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "done")

    def test_done_refused_while_merging_in_queue(self):
        # Catches: hand-closing as done while a live drainer holds the queue row at merging (stage still waiting).
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "waiting")
        run_cli(self.root, "queue", "add", "OMI-1")
        self.assertEqual(run_cli_json(self.root, "queue", "next")["key"], "OMI-1")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "done")
        self.assertEqual(code, 1)
        self.assertIn("OMI-1: cannot set done while it is merging", err)
        self.assertNotEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "done")
        self.assertEqual([(q["key"], q["state"]) for q in run_cli_json(self.root, "queue", "list")],
                         [("OMI-1", "merging")])

    def test_done_allowed_when_blocked_at_active_stage(self):
        # Catches: closing a stopped (blocked) task as done refused as if the squad still worked on it.
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "fixing")
        run_cli(self.root, "move", "OMI-1", "--status", "blocked")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "done")
        self.assertEqual(code, 0, err)
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))

    def test_done_at_waiting_removes_queued_row(self):
        # Catches: a queued row left behind after hand-closing as done, later merged by the next drain.
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "waiting")
        run_cli(self.root, "queue", "add", "OMI-1")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "done")
        self.assertEqual(code, 0, err)
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))
        self.assertEqual(run_cli_json(self.root, "queue", "list"), [])
        fields = [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertIn(("queue", "queued", None), fields)

    def test_stage_done_still_closes_a_merging_item(self):
        # Catches: the hand-done guard refusing the squad's own merge path (stage merging -> done).
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "merging")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--stage", "done", "--actor", "squad")
        self.assertEqual(code, 0, err)
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))

    def test_cancel_with_reason_clears_stage_and_logs_reason(self):
        # Catches: a cancelled task keeping its stage (still queued/ready) or losing its reason.
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "ready")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled",
                               "--reason", "superseded by OMI-2", "--actor", "main")
        self.assertEqual(code, 0, err)
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["status"], item["stage"]), ("cancelled", None))
        fields = [(e["field"], e["old"], e["new"], e["actor"]) for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertIn(("status", "todo", "cancelled", "main"), fields)
        self.assertIn(("stage", "ready", None, "main"), fields)
        self.assertIn(("cancelled", None, "superseded by OMI-2", "main"), fields)

    def test_cancel_without_reason_is_refused(self):
        # Catches: a task cancelled with no recorded reason, via CLI or set_fields.
        run_cli(self.root, "add", "task", "T")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled")
        self.assertEqual(code, 1)
        self.assertIn("cancelled", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")
        conn = open_board(self.root)
        try:
            with self.assertRaises(BoardError):
                with transaction(conn):
                    set_fields(wiring.items_ports(conn), "OMI-1", "main", status="cancelled")
        finally:
            conn.close()
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")

    def test_cancel_refused_while_open_task_depends_on_it(self):
        # Catches: cancelling a task an open task still needs, stranding the dependent.
        run_cli(self.root, "add", "task", "A")          # OMI-1
        run_cli(self.root, "add", "task", "B")          # OMI-2
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "no longer needed")
        self.assertEqual(code, 1)
        self.assertIn("OMI-1: cannot cancel, OMI-2 depend on it; remove the dependency in the plan first", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")
        # Once the dependent is done, the cancel is allowed.
        run_cli(self.root, "move", "OMI-2", "--status", "done")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "no longer needed")[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")

    def test_cancel_allowed_when_dependent_is_cancelled(self):
        # Catches: a cancelled dependent still blocking the cancel of the task it depended on.
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        run_cli(self.root, "move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")

    def test_cancel_refused_while_stage_is_active(self):
        # Catches: cancelling a task the squad is still working on: the pipeline's next stage move would
        # silently un-cancel it, and _finish would clean up a still-running engineer's group.
        run_cli(self.root, "add", "task", "T")
        for stage in ("running", "fixing", "gate", "review", "merging"):
            run_cli(self.root, "move", "OMI-1", "--stage", stage)
            code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
            self.assertEqual(code, 1, stage)
            self.assertIn(f"OMI-1: cannot cancel while the squad works on it (stage {stage}); wait for it to stop", err)
            self.assertNotEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")
        # A waiting task is stopped where main must act, not working: cancelling it is allowed.
        run_cli(self.root, "move", "OMI-1", "--stage", "ready")
        run_cli(self.root, "move", "OMI-1", "--stage", "waiting")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")

    def test_cancel_allowed_when_blocked_at_active_stage(self):
        # Catches: the main reason to cancel (stuck at max attempts, status blocked at fixing/review)
        # refused as if the squad were still working on it.
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "fixing")
        run_cli(self.root, "move", "OMI-1", "--status", "blocked")
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["status"], item["stage"]), ("blocked", "fixing"))
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(code, 0, err)
        item = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((item["status"], item["stage"]), ("cancelled", None))

    def test_cancel_refused_while_merging_in_queue(self):
        # Catches: cancelling a task a live drainer is merging right now.
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "queue", "add", "OMI-1")
        self.assertEqual(run_cli_json(self.root, "queue", "next")["key"], "OMI-1")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(code, 1)
        self.assertIn("OMI-1: cannot cancel while it is merging", err)
        self.assertNotEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")
        self.assertEqual([(q["key"], q["state"]) for q in run_cli_json(self.root, "queue", "list")],
                         [("OMI-1", "merging")])

    def test_cancel_removes_queued_row_and_queue_next_never_returns_it(self):
        # Catches: a queued-but-cancelled task later popped by drain_queue and merged into develop.
        run_cli(self.root, "add", "task", "A")          # OMI-1
        run_cli(self.root, "add", "task", "B")          # OMI-2
        run_cli(self.root, "queue", "add", "OMI-1")
        run_cli(self.root, "queue", "add", "OMI-2")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(code, 0, err)
        self.assertEqual([(q["key"], q["state"]) for q in run_cli_json(self.root, "queue", "list")],
                         [("OMI-2", "queued")])
        self.assertEqual(run_cli_json(self.root, "queue", "next")["key"], "OMI-2")
        fields = [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertIn(("queue", "queued", None), fields)

    def test_cancel_already_cancelled_logs_no_second_event(self):
        # Catches: re-cancelling a cancelled item logging a second `cancelled` event and reporting a change.
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        code, out, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped again")
        self.assertEqual(code, 0, err)
        self.assertIn("no change", out)
        fields = [e["field"] for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertEqual(fields.count("cancelled"), 1)

    def test_cancel_releases_locks(self):
        # Catches: a cancelled task keeping its file locks.
        plan = self.root / "plan.md"
        shutil.copy(FIXTURE, plan)
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")
        run_cli(self.root, "move", "OMI-4", "--stage", "ready")
        run_cli(self.root, "lock", "OMI-4")
        self.assertEqual({l["path"] for l in run_cli_json(self.root, "locks")}, {"c.py"})
        self.assertEqual(run_cli(self.root, "move", "OMI-4", "--status", "cancelled", "--reason", "dropped")[0], 0)
        self.assertEqual(run_cli_json(self.root, "locks"), [])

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
        self.assertEqual(code, 0); self.assertIn("OMI-2", out); self.assertIn("ready", out)
        self.assertNotIn("todo", out)

    def test_add_a_sub_task_of_a_bug_with_files(self):
        run_cli(self.root, "add", "bug", "Crash")
        key = run_cli_json(self.root, "add", "task", "Fix it", "--parent", "OMI-1",
                           "--file", "modify:a.py", "--file", "test:t.py")["key"]
        shown = run_cli_json(self.root, "show", key)
        self.assertEqual(shown["parent"], "OMI-1")
        self.assertEqual(shown["files"], [{"action": "modify", "path": "a.py"},
                                          {"action": "test", "path": "t.py"}])

    def test_add_with_file_none(self):
        code, out, err = run_cli(self.root, "add", "task", "T", "--file", "none")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("add: --file needs <create|modify|test>:<path>", err)
        self.assertEqual(run_cli_json(self.root, "list"), [])

    def test_a_bug_is_done_after_its_second_sub_task(self):
        run_cli(self.root, "add", "bug", "Crash")
        run_cli(self.root, "add", "task", "Part one", "--parent", "OMI-1")
        run_cli(self.root, "add", "task", "Part two", "--parent", "OMI-1")
        run_cli(self.root, "move", "OMI-2", "--status", "done")
        self.assertNotEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "done")
        run_cli(self.root, "move", "OMI-3", "--status", "done")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "done")

    def test_a_second_level_is_refused(self):
        run_cli(self.root, "add", "task", "P")
        run_cli(self.root, "add", "task", "S", "--parent", "OMI-1")
        code, _, err = run_cli(self.root, "add", "task", "S2", "--parent", "OMI-2")
        self.assertEqual(code, 1)
        self.assertIn("only one level is allowed", err)

    def test_hand_over_moves_the_findings(self):
        run_cli(self.root, "add", "task", "Group", "--file", "modify:a.py")
        run_cli(self.root, "move", "OMI-1", "--stage", "waiting")
        run_cli(self.root, "add", "task", "Sub", "--parent", "OMI-1", "--file", "modify:a.py")
        key = run_cli_json(self.root, "finding", "add", "--item", "OMI-1", "--file", "a.py",
                           "--line", "1", "--severity", "nit", "--text", "nit in a.py")["keys"][0]
        run_cli(self.root, "finding", "plan", key, "--item", "OMI-1")
        code, out, err = run_cli(self.root, "hand-over", "OMI-1", "OMI-2")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.strip(), "OMI-1 handed over to OMI-2")
        found = run_cli_json(self.root, "finding", "show", key)
        self.assertEqual((found["status"], found["fixed_by"]), ("planned", "OMI-2"))
        self.assertEqual([f["key"] for f in run_cli_json(self.root, "finding", "list", "--status", "planned")], [key])
        self.assertEqual([(l["path"], l["key"]) for l in run_cli_json(self.root, "locks")], [("a.py", "OMI-2")])
        self.assertIn(("handed_over", None, "OMI-2"),
                      [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-1")])
        help_text = subprocess.run([sys.executable, str(SCRIPT), "hand-over", "--help"],
                                   capture_output=True, text=True, check=True).stdout
        self.assertIn("not for use by hand", " ".join(help_text.split()))

        run_cli(self.root, "add", "task", "Other")
        run_cli(self.root, "add", "task", "Sub2", "--parent", "OMI-3")
        key2 = run_cli_json(self.root, "finding", "add", "--item", "OMI-3", "--file", "a.py",
                            "--line", "2", "--severity", "nit", "--text", "nit in a.py")["keys"][0]
        run_cli(self.root, "finding", "plan", key2, "--item", "OMI-3")
        code, _, err = run_cli(self.root, "hand-over", "OMI-3", "OMI-4")
        self.assertEqual(code, 1)
        self.assertIn("OMI-3 has no started work to hand over", err)
        found2 = run_cli_json(self.root, "finding", "show", key2)
        self.assertEqual((found2["status"], found2["fixed_by"]), ("planned", "OMI-3"))

    def test_hand_over_with_a_held_lock_changes_nothing(self):
        run_cli(self.root, "add", "task", "Group", "--file", "modify:b.py")
        run_cli(self.root, "move", "OMI-1", "--stage", "waiting")
        run_cli(self.root, "add", "task", "Sub", "--parent", "OMI-1", "--file", "modify:a.py")
        run_cli(self.root, "add", "task", "Other", "--file", "modify:a.py")
        run_cli(self.root, "lock", "OMI-1")
        run_cli(self.root, "lock", "OMI-3")
        code, out, err = run_cli(self.root, "hand-over", "OMI-1", "OMI-2")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("locked: a.py (OMI-3)", err)
        group = run_cli_json(self.root, "show", "OMI-1")
        sub = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual((group["status"], group["stage"]), ("todo", "waiting"))
        self.assertEqual((sub["status"], sub["stage"]), ("todo", None))
        self.assertEqual([(l["path"], l["key"]) for l in run_cli_json(self.root, "locks")],
                         [("a.py", "OMI-3"), ("b.py", "OMI-1")])
        group_events = [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertIn(("lock", None, "b.py"), group_events)
        self.assertNotIn(("lock", "b.py", None), group_events)
        sub_events = [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-2")]
        self.assertEqual(sub_events, [("created", None, "Sub"), ("files", None, "a.py")])

    def test_epic_parent_rules(self):
        # Catches: a task hung straight under an epic, or an epic nested under something.
        run_cli(self.root, "add", "epic", "E")
        self.assertEqual(run_cli(self.root, "add", "feature", "F", "--parent", "OMI-1")[0], 0)
        self.assertEqual(run_cli(self.root, "add", "nfr", "N", "--parent", "OMI-1")[0], 0)
        code, _, err = run_cli(self.root, "add", "task", "T", "--parent", "OMI-1")
        self.assertEqual(code, 1); self.assertIn("epic", err)
        run_cli(self.root, "add", "bug", "B")                                      # OMI-4
        self.assertEqual(run_cli(self.root, "edit", "OMI-4", "--parent", "OMI-1")[0], 1)
        self.assertEqual(run_cli(self.root, "edit", "OMI-4", "--parent", "OMI-2")[0], 0)   # a bug under a feature is fine
        self.assertEqual(run_cli(self.root, "add", "epic", "E2", "--parent", "OMI-2")[0], 1)
        run_cli(self.root, "add", "epic", "E2")                                    # OMI-5
        self.assertEqual(run_cli(self.root, "edit", "OMI-5", "--parent", "OMI-1")[0], 1)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["parent"], "OMI-1")

    def test_template_and_body_sections(self):
        code, out, _ = run_cli(self.root, "template", "bug")
        self.assertEqual(code, 0)
        for section in ("## Observed", "## Expected", "## Repro", "## Where", "## Workaround (optional)"):
            self.assertIn(section, out)
        self.assertEqual(run_cli(self.root, "template", "story")[0], 1)
        run_cli(self.root, "add", "bug", "No body")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["body"].strip(), out.strip())   # no body = template
        code, _, err = run_cli(self.root, "add", "bug", "Short", "--body", "## Observed\nboom\n## Expected\nfine")
        self.assertEqual(code, 1); self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("Repro", err); self.assertIn("Where", err); self.assertNotIn("Workaround", err)
        body = "## Observed\nboom\n## Expected\nfine\n## Repro\nrun it\n## Where\napi/x.go"
        self.assertEqual(run_cli(self.root, "add", "bug", "Full", "--body", body)[0], 0)     # optional section left out
        path = self.root / "body.md"; path.write_text("## What\nx\n", encoding="utf-8")
        code, _, err = run_cli(self.root, "add", "chore", "C", "--body-file", str(path))
        self.assertEqual(code, 1); self.assertIn("Why", err)
        path.write_text("## What\nx\n## Why\ny\n", encoding="utf-8")
        self.assertEqual(run_cli_json(self.root, "add", "chore", "C", "--body-file", str(path))["key"], "OMI-3")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["body"], "## What\nx\n## Why\ny\n")

    def test_body_file_may_start_with_a_bom(self):
        path = self.root / "bom.md"
        text = "## Observed\nboom\n## Expected\nfine\n## Repro\nrun it\n## Where\napi/x.go\n"
        path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
        key = run_cli_json(self.root, "add", "bug", "Bom", "--body-file", str(path))["key"]
        self.assertTrue(run_cli_json(self.root, "show", key)["body"].startswith("## Observed"))

    def test_list_and_show_print_kind_tag(self):
        run_cli(self.root, "add", "bug", "Crash"); run_cli(self.root, "add", "feature", "Login")
        _, out, _ = run_cli(self.root, "list")
        self.assertIn("[Bug] Crash", out); self.assertIn("[FR] Login", out)
        _, out, _ = run_cli(self.root, "show", "OMI-2")
        self.assertIn("[FR] Login", out)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["title"], "Login")     # stored without the tag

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

    def test_effective_level(self):
        # Catches: a task without a level left with none, or the fallback ignoring risk.
        run_cli(self.root, "add", "task", "Set", "--level", "low", "--risk", "high")
        run_cli(self.root, "add", "task", "Risky", "--risk", "high")
        run_cli(self.root, "add", "task", "Plain", "--risk", "low")
        run_cli(self.root, "add", "task", "Bare")
        run_cli(self.root, "add", "task", "Mid", "--risk", "medium")
        run_cli(self.root, "add", "task", "Pinned", "--level", "high", "--risk", "low")
        got = [(i["level"], i["effective_level"]) for i in run_cli_json(self.root, "list")]
        self.assertEqual(got, [("low", "low"), (None, "high"), (None, "low"), (None, "low"), (None, "medium"),
                               ("high", "high")])
        self.assertEqual(run_cli(self.root, "add", "task", "Bad", "--level", "huge")[0], 1)

    def test_effective_level_follows_risk(self):
        # Catches: a level-less task not running at its risk's level (low -> low, medium -> medium), or risk
        # overriding an explicit level.
        self.assertEqual((effective_level(None, "low"), effective_level(None, "medium"), effective_level(None, "high"),
                          effective_level(None, None), effective_level("high", "low"), effective_level("low", "high")),
                         ("low", "medium", "high", "low", "high", "low"))

    def test_add_stores_risk_medium(self):
        # Catches: the CLI or the items CHECK refusing medium.
        self.assertEqual(run_cli(self.root, "add", "task", "M", "--risk", "medium")[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["risk"], "medium")
        run_cli(self.root, "edit", "OMI-1", "--risk", "high")
        self.assertEqual(run_cli(self.root, "edit", "OMI-1", "--risk", "medium")[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["risk"], "medium")
        self.assertEqual(run_cli(self.root, "add", "task", "X", "--risk", "extreme")[0], 1)

    def test_add_stores_level(self):
        # Catches: add dropping --level from the fixed INSERT column list.
        run_cli(self.root, "add", "task", "L", "--level", "low")
        run_cli(self.root, "add", "task", "N")
        self.assertEqual([i["level"] for i in run_cli_json(self.root, "list")], ["low", None])

    def test_edit_level(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "edit", "OMI-1", "--level", "low")
        self.assertIn(("level", None, "low"),
                      [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-1")])
        self.assertEqual(run_cli(self.root, "edit", "OMI-1", "--level", "huge")[0], 1)
        run_cli(self.root, "edit", "OMI-1", "--level", "none")
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-1")["level"])
        self.assertIn("LEVEL", run_cli(self.root, "list")[1])
        self.assertIn("effective_level: low", run_cli(self.root, "show", "OMI-1")[1])

    def test_dev_board_with_old_migration_4_gets_new_columns(self):
        # Catches: a board that applied migration 4 before it gained items.level / agent_runs.skills failing to open.
        run_cli(self.root, "add", "task", "T")
        conn = sqlite3.connect(self.root / ".omi/board/board.db", isolation_level=None)
        conn.execute("ALTER TABLE items DROP COLUMN level"); conn.execute("ALTER TABLE agent_runs DROP COLUMN skills")
        conn.close()
        run_cli(self.root, "edit", "OMI-1", "--level", "high")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["level"], "high")
        self.assertEqual(run_cli(self.root, "edit", "OMI-1", "--level", "huge")[0], 1)

    def test_set_files_replaces_and_logs(self):
        # Catches: Files replaced without a `files` event, or a second set keeping the first rows.
        run_cli(self.root, "add", "task", "T")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                self.assertTrue(set_files(wiring.items_ports(conn), "OMI-1",
                                                  [("create", "a.py"), ("modify", "b.py")], "main"))
            with transaction(conn):
                self.assertTrue(set_files(wiring.items_ports(conn), "OMI-1", [("modify", "b.py")], "main"))
            with transaction(conn):
                self.assertFalse(set_files(wiring.items_ports(conn), "OMI-1", [("modify", "b.py")], "main"))
        finally:
            conn.close()
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["files"], [{"action": "modify", "path": "b.py"}])
        events = [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-1")
                  if e["field"] == "files"]
        self.assertEqual(events, [("files", None, "a.py, b.py"), ("files", "a.py, b.py", "b.py")])

    def test_set_files_drops_repeated_paths(self):
        # Catches: a repeated path hitting UNIQUE(item_id, path) instead of keeping the first.
        run_cli(self.root, "add", "task", "T")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                changed = set_files(wiring.items_ports(conn), "OMI-1",
                                          [("modify", "a.py"), ("test", "a.py"), ("create", "b.py")], "main")
        finally:
            conn.close()
        self.assertTrue(changed)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["files"],
                         [{"action": "modify", "path": "a.py"}, {"action": "create", "path": "b.py"}])

    def test_set_files_rejects_bad_action(self):
        # Catches: an unknown file action reaching the CHECK instead of a clean BoardError.
        run_cli(self.root, "add", "task", "T")
        conn = open_board(self.root)
        try:
            with self.assertRaises(BoardError):
                with transaction(conn):
                    set_files(wiring.items_ports(conn), "OMI-1", [("delete", "a.py")], "main")
        finally:
            conn.close()
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["files"], [])

    def test_edit_file_repeatable_replaces_and_dedupes(self):
        # Catches: `--file` appending instead of replacing, duplicates kept, or `--file none` not clearing.
        run_cli(self.root, "add", "task", "T")
        code, _, err = run_cli(self.root, "edit", "OMI-1", "--file", "modify:a.py", "--file", "modify:a.py")
        self.assertEqual(code, 0, err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["files"],
                         [{"action": "modify", "path": "a.py"}])
        run_cli(self.root, "edit", "OMI-1", "--file", "create:c.py", "--file", "test:t.py")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["files"],
                         [{"action": "create", "path": "c.py"}, {"action": "test", "path": "t.py"}])
        code, _, err = run_cli(self.root, "edit", "OMI-1", "--file", "none")
        self.assertEqual(code, 0, err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["files"], [])
        events = [e["field"] for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertEqual(events.count("files"), 3)

    def test_edit_file_bad_exits_2(self):
        # Catches: a malformed --file silently accepted or crashing with a traceback.
        # Ruling: exit 2 per plan Task 10 Step 1 (argparse usage error), not the board's usual 1 — see report.
        run_cli(self.root, "add", "task", "T")
        for bad in ("bad", "delete:a.py", "modify:", ":a.py", "none:a.py"):
            code, _, err = run_cli(self.root, "edit", "OMI-1", "--file", bad)
            self.assertEqual(code, 2, (bad, err))
            self.assertIn("--file", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["files"], [])

    def test_finding_file_without_value_exits_1(self):
        # Catches: cli.py _Parser.error matching any message containing --file (so `finding add
        # --file` with no value, or an unrecognized --file, exits 2/ConfigError instead of 1).
        self.assertEqual(run_cli(self.root, "finding", "add", "--file")[0], 1)
        self.assertEqual(run_cli(self.root, "show", "OMI-1", "--file", "x")[0], 1)

    def test_epic_template_text_is_develops(self):
        expected = (
            "## Goal\n\n"
            "<The outcome the features under this epic add up to.>\n\n"
            "## Features (optional)\n\n"
            "- <A feature, NFR or CR this epic groups; link them with `--parent`.>\n\n"
            "## Done when\n\n"
            "- [ ] <A check that shows the whole epic is done.>\n"
        )
        code, out, err = run_cli(self.root, "template", "epic")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, expected)
        self.assertEqual(run_cli_json(self.root, "add", "epic", "E")["key"], "OMI-1")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["body"], expected)

    def test_cancel_without_reason_at_running_reports_reason_first(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--stage", "running")
        code, _, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled")
        self.assertEqual(code, 1)
        self.assertIn("OMI-1: cancelled needs a reason (--reason <text>)", err)
        self.assertNotIn("while the squad works on it", err)

    def test_edit_parent_onto_epic_with_task_reports_epic_rule(self):
        run_cli(self.root, "add", "epic", "E")
        run_cli(self.root, "add", "task", "T")
        code, _, err = run_cli(self.root, "edit", "OMI-2", "--parent", "OMI-1")
        self.assertEqual(code, 1)
        self.assertIn("a task cannot be in epic OMI-1: an epic holds only feature, nfr, change; "
                      "put it under one of those", err)

    def test_edit_parent_on_an_epic_reports_epic_rule(self):
        run_cli(self.root, "add", "feature", "F")
        run_cli(self.root, "add", "epic", "E")
        code, _, err = run_cli(self.root, "edit", "OMI-2", "--parent", "OMI-1")
        self.assertEqual(code, 1)
        self.assertIn("an epic cannot have a parent", err)

    def test_unknown_template_kind_is_one_line_error(self):
        code, _, err = run_cli(self.root, "template", "nope")
        self.assertEqual(code, 1)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_unknown_add_kind_is_one_line_error(self):
        code, _, err = run_cli(self.root, "add", "nope", "t")
        self.assertEqual(code, 1)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_moved_item_leaves_lists_snapshot_and_milestone_counts_and_show_names_feedback(self):
        run_cli(self.root, "milestone", "add", "v1", "--due", "2026-12-31")
        run_cli(self.root, "add", "feature", "F")
        run_cli(self.root, "edit", "OMI-1", "--milestone", "v1")
        run_cli(self.root, "add", "bug", "omi-board: list fails", "--priority", "p1", "--parent", "OMI-1")
        run_cli(self.root, "edit", "OMI-2", "--milestone", "v1")
        self.assertEqual(run_cli(self.root, "feedback", "adopt", "OMI-2"),
                         (0, "OMI-2 is now FB-1\n", ""))
        self.assertEqual([i["key"] for i in run_cli_json(self.root, "list")], ["OMI-1"])
        conn = open_readonly(self.root)
        try:
            snap = snapshot(wiring.views_ports(conn))
        finally:
            conn.close()
        self.assertEqual([i["key"] for i in snap["items"]], ["OMI-1"])
        self.assertEqual((snap["milestones"][0]["open_items"], snap["milestones"][0]["done_items"]), (0, 1))
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "done")
        code, out, err = run_cli(self.root, "show", "OMI-2")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0], "OMI-2 is now FB-1")
        self.assertIn("[Bug] omi-board: list fails", out)
        self.assertIn("status: ready", out)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["feedback"], "FB-1")
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-1")["feedback"])
        self.assertEqual([e["field"] for e in run_cli_json(self.root, "history", "OMI-2")],
                         ["created", "milestone"])
        self.assertEqual(run_cli_json(self.root, "feedback", "show", "FB-1")["former_item"], "OMI-2")

    def test_waits_for_follows_dependencies_and_done(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        run_cli(self.root, "add", "task", "C")
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        run_cli(self.root, "depend", "OMI-3", "OMI-2")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["waits_for"], ["OMI-1"])
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["waits_for"], ["OMI-2"])
        run_cli(self.root, "move", "OMI-1", "--status", "done")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["waits_for"], [])
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["waits_for"], ["OMI-2"])
        run_cli(self.root, "move", "OMI-2", "--status", "done")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["waits_for"], [])

    def test_parent_waits_for_its_children(self):
        run_cli(self.root, "add", "epic", "E")
        run_cli(self.root, "add", "feature", "F", "--parent", "OMI-1")
        run_cli(self.root, "add", "task", "Blocker")
        run_cli(self.root, "add", "task", "A", "--parent", "OMI-2")
        run_cli(self.root, "add", "task", "B", "--parent", "OMI-2")
        run_cli(self.root, "depend", "OMI-4", "OMI-3")
        run_cli(self.root, "depend", "OMI-5", "OMI-3")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["waits_for"], ["OMI-3"])
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["waits_for"], ["OMI-3"])
        run_cli(self.root, "move", "OMI-3", "--status", "done")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-4")["waits_for"], [])
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["waits_for"], [])
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["waits_for"], [])

    def test_list_carries_readiness_and_plan_fields(self):
        run_cli(self.root, "add", "feature", "F")
        run_cli(self.root, "add", "task", "Blocker")
        run_cli(self.root, "add", "task", "T", "--parent", "OMI-1")
        run_cli(self.root, "depend", "OMI-3", "OMI-2")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.execute("UPDATE items SET plan_path='docs/plans/f.md' WHERE key='OMI-1'")
        finally:
            conn.close()
        got = {i["key"]: i for i in run_cli_json(self.root, "list")}
        self.assertEqual(got["OMI-3"]["waits_for"], ["OMI-2"])
        self.assertEqual(got["OMI-1"]["waits_for"], ["OMI-2"])
        self.assertEqual((got["OMI-1"]["has_plan"], got["OMI-1"]["plan_review"]), (True, None))
        self.assertEqual((got["OMI-3"]["has_plan"], got["OMI-3"]["plan_review"]), (False, None))

    def test_list_over_300_items_uses_two_readiness_queries(self):
        import argparse
        from omi_board.entry.cli import item_commands
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.executemany(
                    "INSERT INTO items(project_id, number, key, kind, title, body, status, priority)"
                    " VALUES (1, ?, ?, 'task', ?, '', 'todo', 'p2')",
                    [(n, f"OMI-{n}", f"T{n}") for n in range(1, 301)])
            statements = []
            conn.set_trace_callback(statements.append)
            try:
                args = argparse.Namespace(status=None, stage=None, kind=None, assignee=None,
                                          milestone=None, label=None, repo=None)
                data, _ = item_commands._cmd_list(args, conn, self.root)
            finally:
                conn.set_trace_callback(None)
            self.assertEqual(len(data), 300)
            readiness = sum(1 for s in statements if "i.kind, i.status" in s or "d.item_id, i.number" in s)
            self.assertGreater(readiness, 0)
            self.assertLessEqual(readiness, 2)
        finally:
            conn.close()

    def test_list_shows_ready_and_waiting_never_todo(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        code, out, err = run_cli(self.root, "list")
        self.assertEqual(code, 0, err)
        self.assertNotIn("todo", out)
        rows = {line.split()[0]: line for line in out.splitlines()[1:]}
        self.assertIn("ready", rows["OMI-1"])
        self.assertIn("waiting", rows["OMI-2"])
        run_cli(self.root, "move", "OMI-1", "--status", "done")
        _, out, _ = run_cli(self.root, "list")
        rows = {line.split()[0]: line for line in out.splitlines()[1:]}
        self.assertIn("ready", rows["OMI-2"])
        self.assertNotIn("waiting", rows["OMI-2"])

    def test_list_status_filters_ready_waiting_and_todo(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        run_cli(self.root, "add", "task", "C")
        run_cli(self.root, "move", "OMI-3", "--status", "done")

        def keys(status):
            return [i["key"] for i in run_cli_json(self.root, "list", "--status", status)]

        self.assertEqual(keys("ready"), ["OMI-1"])
        self.assertEqual(keys("waiting"), ["OMI-2"])
        self.assertEqual(keys("todo"), ["OMI-1", "OMI-2"])

    def test_list_status_rejects_unknown_value_and_lists_the_values(self):
        code, out, err = run_cli(self.root, "list", "--status", "redy")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("status 'redy' must be one of", err)
        for value in ("ready", "waiting", "todo"):
            self.assertIn(value, err)

    def test_list_waiting_json_keeps_stored_status(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        data = run_cli_json(self.root, "list", "--status", "waiting")
        self.assertEqual([(i["key"], i["status"], i["waits_for"]) for i in data],
                         [("OMI-2", "todo", ["OMI-1"])])

    def test_move_refuses_ready_and_waiting(self):
        run_cli(self.root, "add", "task", "T")
        for status in ("ready", "waiting"):
            code, out, err = run_cli(self.root, "move", "OMI-1", "--status", status)
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("OMI-1: the board works out ready and waiting from the dependencies; "
                          "use --status todo", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")
        self.assertEqual(run_cli(self.root, "move", "OMI-1", "--status", "todo")[0], 0)

    def test_show_names_what_an_item_waits_for(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        run_cli(self.root, "add", "task", "C")
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        run_cli(self.root, "depend", "OMI-2", "OMI-3")
        code, out, err = run_cli(self.root, "show", "OMI-2")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertIn("status: waiting", lines)
        self.assertIn("waiting for: OMI-1, OMI-3", lines)
        run_cli(self.root, "move", "OMI-1", "--status", "done")
        run_cli(self.root, "move", "OMI-3", "--status", "done")
        _, out, _ = run_cli(self.root, "show", "OMI-2")
        lines = out.splitlines()
        self.assertIn("status: ready", lines)
        self.assertFalse([line for line in lines if line.startswith("waiting for:")])

    def test_show_explains_an_in_review_parent(self):
        run_cli(self.root, "add", "feature", "F")
        run_cli(self.root, "add", "task", "T", "--parent", "OMI-1")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.execute("UPDATE items SET plan_path='docs/plans/f.md' WHERE key='OMI-1'")
        finally:
            conn.close()
        run_cli(self.root, "move", "OMI-2", "--status", "done")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "in_review")
        for state, findings, expected in ((None, None, "plan review to come"),
                                          ("running", None, "plan review running"),
                                          ("open", 2, "plan review: 2 open findings"),
                                          ("clean", None, "waits for quality control")):
            conn = open_board(self.root)
            try:
                with transaction(conn):
                    conn.execute("UPDATE items SET plan_review=?, plan_review_findings=? WHERE key='OMI-1'",
                                 (state, findings))
            finally:
                conn.close()
            code, out, err = run_cli(self.root, "show", "OMI-1")
            self.assertEqual(code, 0, err)
            self.assertIn(expected, out.splitlines())

    def test_plan_review_open_records_state_and_findings(self):
        run_cli(self.root, "add", "feature", "F")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.execute("UPDATE items SET plan_path='docs/plans/f.md' WHERE key='OMI-1'")
        finally:
            conn.close()
        code, out, err = run_cli(self.root, "plan-review", "OMI-1", "open", "--findings", "2")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "OMI-1: plan_review")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["plan_review"],
                         {"state": "open", "findings": 2})
        events = [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-1")]
        self.assertIn(("plan_review", None, "open (2 findings)"), events)

    def test_edit_parent_refuses_a_plan_task(self):
        plan = self.root / "plan.md"
        shutil.copy(FIXTURE, plan)
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")
        run_cli(self.root, "add", "feature", "Other")
        code, out, err = run_cli(self.root, "edit", "OMI-2", "--parent", "OMI-5")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("OMI-2 is a task of plan.md; import-plan would move it back", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["parent"], "OMI-1")

    def test_move_with_reason_and_parent_is_refused_before_any_write(self):
        run_cli(self.root, "add", "feature", "F")
        run_cli(self.root, "add", "bug", "B")
        code, out, err = run_cli(self.root, "move", "OMI-2", "--parent", "OMI-1", "--reason", "why")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("a cancel reason needs --status cancelled", err)
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-2")["parent"])
        self.assertEqual([e["field"] for e in run_cli_json(self.root, "history", "OMI-2")], ["created"])
        code, out, err = run_cli(self.root, "move", "OMI-2", "--stage", "done", "--reason", "why")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("a cancel reason needs --status cancelled", err)
        self.assertEqual([e["field"] for e in run_cli_json(self.root, "history", "OMI-2")], ["created"])

    def test_move_several_keys_with_status_is_a_usage_error(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        code, out, err = run_cli(self.root, "move", "OMI-1", "OMI-2", "--status", "done")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("--parent", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")

    def test_move_several_to_parent_gives_a_list_and_warnings_on_stderr(self):
        run_cli(self.root, "add", "feature", "F", "--repo", "a")
        run_cli(self.root, "add", "bug", "B1", "--repo", "b")
        run_cli(self.root, "add", "bug", "B2", "--repo", "b")
        code, out, err = run_cli(self.root, "move", "OMI-2", "OMI-3", "--parent", "OMI-1", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), [{"key": "OMI-2", "changed": ["parent"]},
                                           {"key": "OMI-3", "changed": ["parent"]}])
        self.assertIn("OMI-2 is in b, OMI-1 in a: quality control and the release work per repo", err)
        self.assertIn("OMI-3 is in b, OMI-1 in a: quality control and the release work per repo", err)
        code, out, err = run_cli(self.root, "move", "OMI-2", "--parent", "none", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), {"key": "OMI-2", "changed": ["parent"]})
        self.assertEqual(err, "")
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-2")["parent"])

    def test_cancel_parent_with_open_children_is_refused_without_children(self):
        run_cli(self.root, "add", "feature", "F")              # OMI-1
        run_cli(self.root, "add", "task", "A", "--parent", "OMI-1")  # OMI-2
        run_cli(self.root, "add", "task", "B", "--parent", "OMI-1")  # OMI-3
        code, out, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("OMI-1 has open children: OMI-2, OMI-3; add --children to cancel them too", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["status"], "todo")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["status"], "todo")

    def test_cancel_with_children_cancels_the_open_ones_and_parent_with_the_reason(self):
        run_cli(self.root, "add", "feature", "F")              # OMI-1
        for title in ("Done", "A", "B"):
            run_cli(self.root, "add", "task", title, "--parent", "OMI-1")
        self.assertEqual(run_cli(self.root, "move", "OMI-2", "--status", "done")[0], 0)
        code, out, err = run_cli(self.root, "move", "OMI-1", "--status", "cancelled",
                                 "--reason", "scope cut", "--children", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), {"keys": ["OMI-3", "OMI-4", "OMI-1"]})
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["status"], "done")
        for key in ("OMI-1", "OMI-3", "OMI-4"):
            self.assertEqual(run_cli_json(self.root, "show", key)["status"], "cancelled")
            fields = [(e["field"], e["new"]) for e in run_cli_json(self.root, "history", key)]
            self.assertIn(("cancelled", "scope cut"), fields)

    def test_children_with_anything_else_is_a_usage_error(self):
        run_cli(self.root, "add", "feature", "F")
        run_cli(self.root, "add", "task", "T")
        for args in (("move", "OMI-1", "--status", "done", "--children"),
                     ("move", "OMI-1", "--stage", "running", "--children"),
                     ("move", "OMI-2", "--parent", "OMI-1", "--children"),
                     ("move", "OMI-1", "OMI-2", "--status", "cancelled", "--reason", "x", "--children")):
            code, out, err = run_cli(self.root, *args)
            self.assertEqual(code, 1, args)
            self.assertEqual(out, "")
            self.assertIn("--children", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-2")["parent"])

    def test_delete_removes_a_cancelled_item_and_printed_backup_keeps_it(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "not needed")
        code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up")
        self.assertEqual((code, err), (0, ""), err)
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], "deleted: OMI-1")
        self.assertTrue(lines[1].startswith("backup: "))
        path = Path(lines[1].split("backup: ", 1)[1])
        self.assertTrue(path.is_file())
        conn = sqlite3.connect(path)
        try:
            self.assertEqual(conn.execute("SELECT key, status FROM items").fetchall(), [("OMI-1", "cancelled")])
        finally:
            conn.close()
        self.assertEqual(run_cli_json(self.root, "list"), [])
        code, out, err = run_cli(self.root, "show", "OMI-1")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out.splitlines()[0], r"^OMI-1 deleted \d{4}-\d{2}-\d{2} by main: cleaning up$")

    def test_delete_dry_run_lists_the_same_keys_and_changes_nothing(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        for key in ("OMI-1", "OMI-2"):
            run_cli(self.root, "move", key, "--status", "cancelled", "--reason", "dropped")
        code, out, err = run_cli(self.root, "delete", "OMI-1", "OMI-2", "--reason", "cleaning up", "--dry-run", "--json")
        self.assertEqual((code, err), (0, ""), err)
        self.assertEqual(json.loads(out), {"deleted": ["OMI-1", "OMI-2"], "backup": None, "dry_run": True})
        self.assertEqual([i["key"] for i in run_cli_json(self.root, "list")], ["OMI-1", "OMI-2"])
        self.assertEqual(run_cli_json(self.root, "list", "--deleted"), [])
        backups = self.root / ".omi/board/backups"
        self.assertFalse(backups.exists() and any(backups.iterdir()))

    def test_delete_refused_writes_no_backup(self):
        run_cli(self.root, "add", "task", "T")
        code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("OMI-1 is todo: only cancelled items are deleted", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "todo")
        self.assertFalse((self.root / ".omi/board/backups").exists())

    def test_delete_with_blank_reason_writes_no_backup(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "  ")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("delete needs a reason", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")
        self.assertFalse((self.root / ".omi/board/backups").exists())

    def test_delete_with_failing_backup_deletes_nothing(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        (self.root / ".omi/board/backups").write_text("not a folder", encoding="utf-8")
        code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.strip())
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")

    def test_show_and_edit_a_deleted_key(self):
        run_cli(self.root, "add", "bug", "Bad crash")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "duplicate")
        run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up", "--actor", "eng-1")
        code, out, err = run_cli(self.root, "show", "OMI-1")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertRegex(lines[0], r"^OMI-1 deleted \d{4}-\d{2}-\d{2} by eng-1: cleaning up$")
        self.assertIn("bug", lines[1])
        self.assertIn("Bad crash", lines[2])
        data = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual(set(data), {"key", "deleted"})
        self.assertEqual((data["key"], data["deleted"]["reason"], data["deleted"]["actor"],
                          data["deleted"]["kind"], data["deleted"]["title"]),
                         ("OMI-1", "cleaning up", "eng-1", "bug", "Bad crash"))
        code, out, err = run_cli(self.root, "edit", "OMI-1", "--title", "New")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("unknown item OMI-1 (deleted ", err)

    def test_list_deleted_is_newest_first(self):
        run_cli(self.root, "add", "task", "First")
        run_cli(self.root, "add", "task", "Second")
        for key in ("OMI-1", "OMI-2"):
            run_cli(self.root, "move", key, "--status", "cancelled", "--reason", "dropped")
        run_cli(self.root, "delete", "OMI-1", "--reason", "first")
        run_cli(self.root, "delete", "OMI-2", "--reason", "second")
        data = run_cli_json(self.root, "list", "--deleted")
        self.assertEqual([(d["key"], d["reason"]) for d in data], [("OMI-2", "second"), ("OMI-1", "first")])
        code, out, err = run_cli(self.root, "list", "--deleted")
        self.assertEqual((code, err), (0, ""))
        self.assertLess(out.index("OMI-2"), out.index("OMI-1"))

    def test_delete_warns_when_the_plan_still_has_the_task(self):
        plan = self.root / "plan.md"
        shutil.copy(FIXTURE, plan)
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")
        run_cli(self.root, "move", "OMI-3", "--status", "cancelled", "--reason", "dropped")
        run_cli(self.root, "delete", "OMI-3", "--reason", "cleaning up")
        run_cli(self.root, "move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        code, out, err = run_cli(self.root, "delete", "OMI-2", "--reason", "cleaning up", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["deleted"], ["OMI-2"])
        self.assertEqual(err.strip(), "warning: OMI-2 is still Task 1 of plan.md: import-plan will create it again")

    def _plan_cancelled_task(self):
        plan = self.root / "plan.md"
        shutil.copy(FIXTURE, plan)
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")
        for key in ("OMI-3", "OMI-2"):
            run_cli(self.root, "move", key, "--status", "cancelled", "--reason", "dropped")
        run_cli(self.root, "delete", "OMI-3", "--reason", "cleaning up")
        return plan

    def test_delete_warns_when_the_plan_file_is_not_valid_utf8(self):
        plan = self._plan_cancelled_task()
        plan.write_bytes(b"\xff\xfe\n### Task 1: Alpha\n")
        code, out, err = run_cli(self.root, "delete", "OMI-2", "--reason", "cleaning up")
        self.assertEqual((code, err), (0, ""))

    def test_deleting_a_sub_task_still_in_the_plan_warns(self):
        plan = self.root / "plan.md"
        plan.write_text("### Task 5: Group\n\n### Task 5.1: Part\n", encoding="utf-8")
        run_cli(self.root, "add", "task", "Part")
        conn = sqlite3.connect(self.root / ".omi/board/board.db", isolation_level=None)
        try:
            conn.execute("UPDATE items SET plan_path='plan.md', plan_task_number=5, plan_sub_number=1"
                         " WHERE key='OMI-1'")
        finally:
            conn.close()
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up")
        self.assertEqual(code, 0, err)
        self.assertIn("OMI-1 is still Task 5.1 of plan.md: import-plan will create it again", err)

    def test_delete_warns_nothing_for_a_feature_row_with_number_zero(self):
        plan = self.root / "plan.md"
        plan.write_text("### Task 0: Feature row\n", encoding="utf-8")
        run_cli(self.root, "add", "task", "T")
        conn = sqlite3.connect(self.root / ".omi/board/board.db", isolation_level=None)
        try:
            conn.execute("UPDATE items SET plan_path='plan.md', plan_task_number=0, plan_sub_number=0"
                         " WHERE key='OMI-1'")
        finally:
            conn.close()
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up")
        self.assertEqual((code, err), (0, ""))

    def test_delete_backup_sqlite_error_exits_1_and_deletes_nothing(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        with mock.patch("omi_board.entry.cli.item_commands.backup",
                                 side_effect=sqlite3.DatabaseError("disk I/O error")):
            code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("delete could not back up the board: disk I/O error", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")

    def test_delete_backup_locked_error_exits_3_and_deletes_nothing(self):
        run_cli(self.root, "add", "task", "T")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        with mock.patch("omi_board.entry.cli.item_commands.backup",
                                 side_effect=sqlite3.OperationalError("database is locked")):
            code, out, err = run_cli(self.root, "delete", "OMI-1", "--reason", "cleaning up")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("omi-board: database busy, retry:", err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["status"], "cancelled")

    def test_delete_warns_nothing_when_the_plan_file_is_gone(self):
        plan = self._plan_cancelled_task()
        plan.unlink()
        code, out, err = run_cli(self.root, "delete", "OMI-2", "--reason", "cleaning up")
        self.assertEqual((code, err), (0, ""))

    def test_delete_warns_nothing_when_the_task_heading_is_only_fenced(self):
        plan = self._plan_cancelled_task()
        plan.write_text("```markdown\n### Task 1: Alpha\n```\n", encoding="utf-8")
        code, out, err = run_cli(self.root, "delete", "OMI-2", "--reason", "cleaning up")
        self.assertEqual((code, err), (0, ""))

    def test_delete_warns_when_the_plan_heading_number_is_padded(self):
        plan = self._plan_cancelled_task()
        plan.write_text(plan.read_text(encoding="utf-8").replace("### Task 1: Alpha", "### Task 01: Alpha"),
                        encoding="utf-8")
        code, out, err = run_cli(self.root, "delete", "OMI-2", "--reason", "cleaning up")
        self.assertEqual(code, 0, err)
        self.assertIn("OMI-2 is still Task 1 of plan.md: import-plan will create it again", err)

    def test_delete_warns_nothing_when_the_plan_cannot_be_parsed(self):
        plan = self._plan_cancelled_task()
        plan.write_text("### Task 1: Alpha\n\n**Files:**\n- Weird: a.py\n", encoding="utf-8")
        code, out, err = run_cli(self.root, "delete", "OMI-2", "--reason", "cleaning up")
        self.assertEqual((code, err), (0, ""))

    def test_list_deleted_refuses_other_filters(self):
        for flag in ("status", "stage", "kind", "assignee", "milestone", "label", "repo"):
            code, out, err = run_cli(self.root, "list", "--deleted", f"--{flag}", "x")
            self.assertEqual((code, out), (1, ""), flag)
            self.assertIn("--deleted takes no other filter", err)

    def test_concurrent_adds(self):                     # Review Focus 1
        # Catches: two background dispatches getting the same number or "database is locked".
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "--root", str(self.root), "add", "task", f"t{i}", "--json"],
                                  stdout=subprocess.PIPE, text=True) for i in range(8)]
        keys = [json.loads(p.communicate(timeout=60)[0])["key"] for p in procs]
        self.assertEqual(sorted(keys, key=lambda k: int(k.split("-")[1])), [f"OMI-{i}" for i in range(1, 9)])


if __name__ == "__main__":
    unittest.main()
