"""Read-only snapshot for the web view."""
import re
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json
from omi_board.entry.wiring import views_ports
from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.shared.adapters.sqlite.connection import open_board, open_readonly, transaction
from omi_board.views.use_cases.snapshot import snapshot


class Snapshot(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.keys = {}
        for name in ("T1", "T2", "T3"):
            key = run_cli_json(self.root, "add", "task", name, "--parent", "OMI-1")["key"]
            self.keys[name] = key
        self.t1, self.t2, self.t3 = (self.keys[n] for n in ("T1", "T2", "T3"))
        for stage in ("running", "review"):
            run_cli(self.root, "move", self.t1, "--stage", stage)
        run_cli(self.root, "move", self.t2, "--status", "done")
        run_cli(self.root, "agent-run", "add", self.t1, "--slot", "eng-1", "--outcome", "pass", "--cost", "0.31")
        run_cli(self.root, "finding", "add", "--item", self.t1, "--file", "a.py", "--line", "3",
                "--severity", "nit", "--text", "x")
        self.conn = open_readonly(self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def snap(self):
        return snapshot(views_ports(self.conn))

    def items(self):
        return {i["key"]: i for i in self.snap()["items"]}

    def test_documents_in_snapshot(self):
        # Catches: docs missing from the snapshot.
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/specs/shop.md").write_text("# Shop\n", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        snap = self.snap()
        self.assertEqual([d["path"] for d in snap["documents"]], ["docs/specs/shop.md"])
        self.assertNotIn("content", snap["documents"][0])

    def test_stage_since_and_run(self):
        items = self.items()
        last = [h for h in run_cli_json(self.root, "history", self.t1) if h["field"] == "stage"][-1]
        t1 = items[self.t1]
        self.assertEqual(t1["stage_since"], last["at"])
        self.assertEqual((t1["cost_usd"], t1["runs"]), (0.31, 1))
        self.assertEqual(t1["last_run"]["outcome"], "pass")
        self.assertIsNone(items[self.t3]["last_run"])
        self.assertIsNone(items[self.t3]["stage_since"])

    def test_stage_before_for_waiting(self):
        # Catches: a waiting item losing the step it stopped at.
        for stage in ("gate", "waiting"):
            run_cli(self.root, "move", self.t1, "--stage", stage)
        items = self.items()
        self.assertEqual(items[self.t1]["stage_before"], "gate")
        self.assertIsNone(items[self.t3]["stage_before"])

    def test_waiting_survives_gate_round_trip(self):
        # Catches: waiting -> gate -> waiting restarting the timer and naming gate as the stop step.
        run_cli(self.root, "move", self.t1, "--stage", "waiting")
        for stage in ("gate", "waiting"):
            run_cli(self.root, "move", self.t1, "--stage", stage)
        stages = [h for h in run_cli_json(self.root, "history", self.t1) if h["field"] == "stage"]
        first = [h for h in stages if h["new"] == "waiting"][0]
        t1 = self.items()[self.t1]
        self.assertEqual(t1["stage_before"], "review")
        self.assertEqual(t1["stage_since"], first["at"])

    def test_waiting_merging_round_trip_is_a_new_stop(self):
        # Catches: a rebase conflict (waiting -> merging -> waiting) keeping the first stop.
        for stage in ("waiting", "merging", "waiting"):
            run_cli(self.root, "move", self.t1, "--stage", stage)
        stages = [h for h in run_cli_json(self.root, "history", self.t1) if h["field"] == "stage"]
        second = [h for h in stages if h["new"] == "waiting"][1]
        t1 = self.items()[self.t1]
        self.assertEqual(t1["stage_before"], "merging")
        self.assertEqual(t1["stage_since"], second["at"])

    def test_rechecking_gate_after_merging_keeps_first_gate_time(self):
        # Catches: a re-check gate shown as the Gate step instead of Merge, and its time replacing the first gate's.
        for stage in ("running", "gate", "review", "merging", "gate"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        stages = [h for h in run_cli_json(self.root, "history", self.t3) if h["field"] == "stage"]
        first_gate = [h for h in stages if h["new"] == "gate"][0]["at"]
        first_merging = [h for h in stages if h["new"] == "merging"][0]["at"]
        t3 = self.items()[self.t3]
        self.assertTrue(t3["rechecking"])
        self.assertEqual(t3["trail"]["gate"], first_gate)
        self.assertEqual(t3["trail"]["merging"], first_merging)

    def test_rechecking_clears_on_return_to_merging(self):
        # Catches: the return to merging after a re-check overwriting the merge's start time.
        for stage in ("running", "gate", "review", "merging", "gate", "merging"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        stages = [h for h in run_cli_json(self.root, "history", self.t3) if h["field"] == "stage"]
        first_gate = [h for h in stages if h["new"] == "gate"][0]["at"]
        first_merging = [h for h in stages if h["new"] == "merging"][0]["at"]
        t3 = self.items()[self.t3]
        self.assertFalse(t3["rechecking"])
        self.assertEqual(t3["trail"]["gate"], first_gate)
        self.assertEqual(t3["trail"]["merging"], first_merging)

    def test_rechecking_parked_at_waiting_from_recheck_gate(self):
        # Catches: an item parked at waiting from a re-check gate losing its Merge step.
        for stage in ("running", "gate", "review", "merging", "gate", "waiting"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        t3 = self.items()[self.t3]
        self.assertEqual(t3["stage"], "waiting")
        self.assertEqual(t3["stage_before"], "gate")
        self.assertTrue(t3["rechecking"])

    def test_recheck_failure_counts_under_merging(self):
        # Catches: a failed re-check sending the engineer back counted at Gate instead of Merge.
        for stage in ("running", "gate", "review", "merging", "gate", "fixing"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        t3 = self.items()[self.t3]
        self.assertEqual(t3["reworks"], {"merging": 1})
        self.assertFalse(t3["rechecking"])

    def test_merging_fixing_gate_is_not_rechecking(self):
        # Catches: a normal gate after a merge fix round being mistaken for a re-check.
        for stage in ("running", "gate", "review", "merging", "fixing", "gate"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        t3 = self.items()[self.t3]
        self.assertFalse(t3["rechecking"])
        self.assertEqual(t3["reworks"], {"merging": 1})

    def test_queued_flag(self):
        # Catches: an item in the merge queue (still at its review stage) not marked queued, or a merging one marked so.
        self.assertFalse(self.items()[self.t3]["queued"])
        run_cli(self.root, "queue", "add", self.t3)
        self.assertTrue(self.items()[self.t3]["queued"])
        run_cli(self.root, "queue", "next")
        self.assertFalse(self.items()[self.t3]["queued"])
        run_cli(self.root, "queue", "done", self.t3)
        self.assertFalse(self.items()[self.t3]["queued"])

    def test_rework_from_waiting_counts_under_stage_before_wait(self):
        # Catches: review -> waiting -> fixing counted at waiting instead of one round sent back at Review.
        for stage in ("waiting", "fixing"):
            run_cli(self.root, "move", self.t1, "--stage", stage)
        self.assertEqual(self.items()[self.t1]["reworks"], {"review": 1})

    def test_rework_from_waiting_with_gate_round_trip(self):
        # Catches: waiting -> gate -> waiting -> fixing counted at gate or waiting instead of Review.
        for stage in ("waiting", "gate", "waiting", "fixing"):
            run_cli(self.root, "move", self.t1, "--stage", stage)
        self.assertEqual(self.items()[self.t1]["reworks"], {"review": 1})

    def test_rework_via_waiting_from_recheck_gate_counts_under_merging(self):
        # Catches: merging -> gate (re-check) -> waiting -> fixing counted at gate instead of Merge.
        for stage in ("running", "gate", "review", "merging", "gate", "waiting", "fixing"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        self.assertEqual(self.items()[self.t3]["reworks"], {"merging": 1})

    def test_rework_via_waiting_from_recheck_with_round_trip(self):
        # Catches: merging -> gate -> waiting -> gate -> waiting -> fixing counted at gate instead of Merge.
        for stage in ("running", "gate", "review", "merging", "gate", "waiting", "gate", "waiting", "fixing"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        self.assertEqual(self.items()[self.t3]["reworks"], {"merging": 1})

    def test_trail_keeps_exits_from_recheck_gate(self):
        # Catches: done, fixing and waiting entered from a re-check's gate being left out of the trail.
        for stage in ("running", "gate", "review", "merging", "gate", "done"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        stages = [h for h in run_cli_json(self.root, "history", self.t3) if h["field"] == "stage"]
        done_at = [h for h in stages if h["new"] == "done"][0]["at"]
        first_gate = [h for h in stages if h["new"] == "gate"][0]["at"]
        first_merging = [h for h in stages if h["new"] == "merging"][0]["at"]
        t3 = self.items()[self.t3]
        self.assertEqual(t3["trail"]["done"], done_at)
        self.assertEqual(t3["trail"]["gate"], first_gate)
        self.assertEqual(t3["trail"]["merging"], first_merging)

    def test_trail_keeps_fixing_and_waiting_from_recheck_gate(self):
        # Catches: fixing and waiting entered from a re-check's gate being left out of the trail.
        for stage in ("running", "gate", "review", "merging", "gate", "fixing"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        stages = [h for h in run_cli_json(self.root, "history", self.t3) if h["field"] == "stage"]
        fixing_at = [h for h in stages if h["new"] == "fixing"][0]["at"]
        self.assertEqual(self.items()[self.t3]["trail"]["fixing"], fixing_at)
        for stage in ("running", "gate", "review", "merging", "gate", "waiting"):
            run_cli(self.root, "move", self.t2, "--stage", stage)
        stages2 = [h for h in run_cli_json(self.root, "history", self.t2) if h["field"] == "stage"]
        waiting_at = [h for h in stages2 if h["new"] == "waiting"][0]["at"]
        self.assertEqual(self.items()[self.t2]["trail"]["waiting"], waiting_at)

    def test_rework_from_waiting_entered_from_running(self):
        # Catches: running -> waiting -> fixing counted at waiting instead of the running step.
        for stage in ("running", "waiting", "fixing"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        self.assertEqual(self.items()[self.t3]["reworks"], {"running": 1})

    def test_trail_reworks_agents(self):
        for stage in ("running", "gate", "fixing", "gate", "review", "fixing"):
            run_cli(self.root, "move", self.t1, "--stage", stage)
        run_cli(self.root, "agent-run", "start", self.t1, "--slot", "eng-1", "--model", "opus", "--effort", "high",
                "--harness", "claudecode", "--account", "minibox.ttin")
        t1 = self.items()[self.t1]
        gates = [h["at"] for h in run_cli_json(self.root, "history", self.t1)
                 if h["field"] == "stage" and h["new"] == "gate"]
        self.assertEqual(t1["reworks"], {"gate": 1, "review": 1})
        self.assertEqual(t1["trail"]["gate"], gates[1])
        self.assertEqual(t1["agents"]["engineer"]["model"], "opus")
        self.assertEqual(t1["agents"]["engineer"]["harness"], "claudecode")
        self.assertEqual(t1["agents"]["engineer"]["account"], "minibox.ttin")
        self.assertEqual(t1["agents"]["engineer"]["outcome"], "running")
        self.assertIsNone(t1["agents"]["review"])

    def test_findings_and_events(self):
        snap = self.snap()
        self.assertEqual(self.items()[self.t1]["open_findings"], 1)
        self.assertLessEqual(len(snap["events"]), 30)
        newest = self.conn.execute("SELECT new_value FROM item_events ORDER BY id DESC LIMIT 1").fetchone()[0]
        self.assertEqual(snap["events"][0]["new"], newest)
        self.assertEqual(set(snap["events"][0]), {"key", "at", "actor", "field", "old", "new"})

    def test_snapshot_findings_are_unhandled_only(self):
        for sev in ("risk", "q", "nit"):
            run_cli(self.root, "finding", "add", "--item", self.t1, "--file", "b.py", "--line", "4",
                    "--severity", sev, "--text", "t-" + sev)
        run_cli(self.root, "finding", "plan", "F-2", "--item", self.t3)
        run_cli(self.root, "finding", "plan", "F-3", "--item", self.t2)
        run_cli(self.root, "finding", "resolve", "--item", self.t2)
        run_cli(self.root, "finding", "dismiss", "F-4", "--reason", "no")
        got = {f["key"]: f for f in self.snap()["findings"]}
        self.assertEqual(set(got), {"F-1", "F-2"})
        self.assertEqual(got["F-1"]["status"], "open")
        self.assertEqual(got["F-2"]["status"], "planned")
        self.assertEqual(got["F-2"]["found_in"], self.t1)
        self.assertEqual(got["F-2"]["fixed_by"], self.t3)
        self.assertIsNone(got["F-1"]["fixed_by"])
        self.assertEqual(set(got["F-1"]), {"key", "status", "severity", "repo", "file", "line_start", "line_end",
                                           "text", "found_in", "fixed_by", "created_at"})

    def test_feedback_rows_have_no_body_and_a_last_seen_date(self):
        # Catches: feedback missing from the snapshot, a report's body leaking in, or a wrong seen/last_seen.
        body = ("## What happened\n\nIt broke.\n\n## Expected\n\nIt works.\n\n## Framework\n\nomi-board 0.1\n\n"
                "## Reproduce\n\n1. Run.\n\n## Occurrences\n\n- 2026-12-11 other omi-board 0.1\n"
                "- 2026-12-09 minibox omi-board 0.1\n")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                reports = SqliteReports(conn)
                first = reports.add("bug", "omi-squad", "gate ignores paths", body, False)
                second = reports.add("idea", "omi-board", "a page for feedback", "text", False)
        finally:
            conn.close()
        feedback = {r["key"]: r for r in self.snap()["feedback"]}
        self.assertEqual(set(feedback), {first, second})
        self.assertEqual(set(feedback[first]),
                         {"key", "kind", "status", "plugin", "title", "blocked", "reason", "same_as",
                          "former_item", "fixes", "created_at", "seen", "last_seen"})
        self.assertEqual((feedback[first]["status"], feedback[first]["seen"], feedback[first]["last_seen"]),
                         ("new", 2, "2026-12-11"))
        self.assertEqual((feedback[second]["status"], feedback[second]["seen"]), ("new", 0))
        self.assertEqual(feedback[second]["last_seen"], feedback[second]["created_at"][:10])

    def test_items_match_cli(self):
        cli = {i["key"]: i for i in run_cli_json(self.root, "list")}
        got = self.items()
        self.assertEqual(set(cli), set(got))
        for key, expected in cli.items():
            self.assertEqual({k: got[key][k] for k in expected}, expected)

    def test_live_sign(self):
        # Catches: an item's sign of life (or its absence) or its count missing from the snapshot.
        self.assertIsNone(self.items()[self.t1]["live"])
        run_cli(self.root, "live", "beat", self.t1 + "=working:14/36", self.t3 + "=waiting_slot")
        items = self.items()
        self.assertEqual(items[self.t1]["live"]["state"], "working")
        self.assertTrue(items[self.t1]["live"]["at"])
        self.assertEqual((items[self.t1]["live"]["done"], items[self.t1]["live"]["total"]), (14, 36))
        self.assertEqual(items[self.t3]["live"]["state"], "waiting_slot")
        self.assertEqual((items[self.t3]["live"]["done"], items[self.t3]["live"]["total"]), (None, None))
        self.assertIsNone(items[self.t2]["live"])
        run_cli(self.root, "live", "clear", self.t1)
        self.assertIsNone(self.items()[self.t1]["live"])

    def test_quality_agent_in_snapshot(self):
        # Catches: a quality control run missing from agents, or an item without one showing a quality agent.
        chore = run_cli_json(self.root, "add", "chore", "Quality control")["key"]
        run_cli(self.root, "agent-run", "add", chore, "--slot", "quality-control-engineer",
                "--profile", "quality-control-engineer", "--model", "opus", "--harness", "claudecode",
                "--outcome", "pass")
        items = self.items()
        quality = items[chore]["agents"]["quality"]
        self.assertEqual((quality["slot"], quality["profile"], quality["model"], quality["harness"]),
                         ("quality-control-engineer", "quality-control-engineer", "opus", "claudecode"))
        self.assertTrue(quality["at"])
        self.assertIsNone(items[self.t1]["agents"]["quality"])

    def test_first_fixing_is_not_a_rework_from_the_newest_event(self):
        # Catches: a first hand-placed `fixing` reading the newest event as its predecessor, so an item
        # now at a re-check gate shows a false "sent back 1x" at Merge (F-250).
        for stage in ("fixing", "gate", "review", "merging", "gate"):
            run_cli(self.root, "move", self.t3, "--stage", stage)
        t3 = self.items()[self.t3]
        self.assertTrue(t3["rechecking"])
        self.assertNotIn("merging", t3["reworks"])

    def test_items_carry_level(self):
        run_cli(self.root, "edit", self.t1, "--level", "low", "--risk", "high")
        got = self.items()
        self.assertEqual((got[self.t1]["level"], got[self.t1]["effective_level"]), ("low", "low"))
        self.assertEqual((got[self.t2]["level"], got[self.t2]["effective_level"]), (None, "low"))


    def test_waits_for_and_plan_fields(self):
        run_cli(self.root, "add", "task", "Blocker")
        run_cli(self.root, "depend", self.t3, "OMI-5")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.execute("UPDATE items SET plan_path='docs/plans/shop.md', plan_review='open',"
                             " plan_review_findings=2 WHERE key='OMI-1'")
        finally:
            conn.close()
        items = self.items()
        self.assertEqual(items[self.t3]["waits_for"], ["OMI-5"])
        self.assertEqual(items[self.t1]["waits_for"], [])
        self.assertEqual((items["OMI-1"]["has_plan"], items["OMI-1"]["plan_review"]),
                         (True, {"state": "open", "findings": 2}))
        self.assertEqual((items[self.t3]["has_plan"], items[self.t3]["plan_review"]), (False, None))

    def test_readiness_queries_over_300_items(self):
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.executemany(
                    "INSERT INTO items(project_id, number, key, kind, title, body, status, priority)"
                    " VALUES (1, ?, ?, 'task', ?, '', 'todo', 'p2')",
                    [(n, f"OMI-{n}", f"T{n}") for n in range(5, 305)])
        finally:
            conn.close()
        statements = []
        self.conn.set_trace_callback(statements.append)
        try:
            snap = snapshot(views_ports(self.conn))
        finally:
            self.conn.set_trace_callback(None)
        self.assertEqual(len(snap["items"]), 304)
        readiness = sum(1 for s in statements if "i.kind, i.status" in s or "d.item_id, i.number" in s)
        self.assertGreater(readiness, 0)
        self.assertLessEqual(readiness, 2)


class SnapshotWholeDict(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.key = run_cli_json(self.root, "add", "task", "Build it", "--parent", "OMI-1")["key"]
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "eng-1", "--outcome", "pass",
                "--model", "opus", "--cost", "0.31")
        run_cli(self.root, "finding", "add", "--item", self.key, "--file", "a.py", "--line", "3",
                "--severity", "nit", "--text", "x")
        self.conn = open_readonly(self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_snapshot_equals_todays_dict_for_one_epic_one_task_one_run_one_finding(self):
        # Catches: any field of today's snapshot JSON changing shape or value in the move.
        snap = snapshot(views_ports(self.conn))
        self.assertRegex(snap["generated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        stamp = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"

        def scrub(value):
            if isinstance(value, str) and re.match(stamp, value):
                return "T"
            if isinstance(value, dict):
                return {k: scrub(v) for k, v in value.items()}
            if isinstance(value, list):
                return [scrub(v) for v in value]
            return value

        scrubbed = scrub({**snap, "generated_at": "T"})
        self.assertEqual(scrubbed, {
            "project": self.root.name,
            "generated_at": "T",
            "milestones": [],
            "items": [
                {"key": "OMI-1", "kind": "feature", "title": "Shop", "status": "todo", "stage": None,
                 "priority": "p2", "assignee": None, "risk": None, "level": None, "effective_level": "low",
                 "estimate": None, "repo": None, "plan_task_number": None, "parent": None, "milestone": None,
                 "labels": [], "files": [], "depends_on": [], "links": [], "waits_for": [], "has_plan": False,
                 "plan_review": None, "rechecking": False, "queued": False,
                 "live": None,
                 "stage_since": None, "stage_before": None, "cost_usd": 0, "runs": 0, "last_run": None,
                 "open_findings": 0, "trail": {}, "reworks": {},
                 "agents": {"engineer": None, "review": None, "quality": None}},
                {"key": "OMI-2", "kind": "task", "title": "Build it", "status": "todo", "stage": None,
                 "priority": "p2", "assignee": None, "risk": None, "level": None, "effective_level": "low",
                 "estimate": None, "repo": None, "plan_task_number": None, "parent": "OMI-1", "milestone": None,
                 "labels": [], "files": [], "depends_on": [], "links": [], "sub_tasks": [], "waits_for": [],
                 "has_plan": False,
                 "plan_review": None, "rechecking": False, "queued": False,
                 "live": None,
                 "stage_since": None, "stage_before": None, "cost_usd": 0.31, "runs": 1,
                 "last_run": {"slot": "eng-1", "outcome": "pass", "model": "opus", "at": "T"},
                 "open_findings": 1, "trail": {}, "reworks": {},
                 "agents": {"engineer": {"slot": "eng-1", "model": "opus", "effort": None, "profile": None,
                                         "harness": None, "account": None, "outcome": "pass", "at": "T"},
                            "review": None, "quality": None}},
            ],
            "locks": [],
            "queue": [],
            "findings": [
                {"key": "F-1", "status": "open", "severity": "nit", "repo": None, "file": "a.py",
                 "line_start": 3, "line_end": None, "text": "x", "found_in": "OMI-2", "fixed_by": None,
                 "created_at": "T"}],
            "feedback": [],
            "documents": [],
            "events": [
                {"key": "OMI-2", "at": "T", "actor": "main", "field": "finding", "old": None, "new": "F-1 open"},
                {"key": "OMI-2", "at": "T", "actor": "main", "field": "created", "old": None, "new": "Build it"},
                {"key": "OMI-1", "at": "T", "actor": "main", "field": "created", "old": None, "new": "Shop"},
            ],
            "totals": {"runs": 1, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
                       "cache_creation_tokens": 0, "cost_usd": 0.31, "today_cost_usd": 0.31},
        })


class AgentSlots(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.key = run_cli_json(self.root, "add", "task", "Sửa lỗi đơn hàng", "--parent", "OMI-1")["key"]
        self.other = run_cli_json(self.root, "add", "task", "Trang chủ", "--parent", "OMI-1")["key"]

    def tearDown(self):
        self._tmp.cleanup()

    def agents(self, key):
        conn = open_readonly(self.root)
        try:
            return {i["key"]: i for i in snapshot(views_ports(conn))["items"]}[key]["agents"]
        finally:
            conn.close()

    def test_agents_match_role_and_old_slot(self):
        # Catches: the board ignoring engineer runs recorded under the role name instead of the old seat number.
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "eng-1", "--outcome", "pass")
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "engineer", "--outcome", "pass")
        self.assertEqual(self.agents(self.key)["engineer"]["slot"], "engineer")
        run_cli(self.root, "agent-run", "add", self.other, "--slot", "reviewer", "--outcome", "pass")
        self.assertEqual(self.agents(self.other)["review"]["slot"], "reviewer")


if __name__ == "__main__":
    unittest.main()
