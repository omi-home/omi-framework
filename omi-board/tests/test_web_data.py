"""Read-only snapshot for the web view."""
import os
import sqlite3
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json
from omi_board.store import BoardError
from omi_board.web_data import item_detail, open_readonly, snapshot


class WebData(unittest.TestCase):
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

    def items(self):
        return {i["key"]: i for i in snapshot(self.conn)["items"]}

    def test_no_board(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(BoardError) as cm:
                open_readonly(make_root(empty))
        self.assertIn("no board yet", str(cm.exception))

    def test_relative_root(self):
        parent = os.path.dirname(self.root.resolve())
        cwd = os.getcwd()
        os.chdir(parent)
        try:
            conn = open_readonly(type(self.root)(os.path.basename(self.root)))
            conn.close()
        finally:
            os.chdir(cwd)

    def test_documents_in_snapshot_and_item_detail(self):
        # Catches: docs missing from the snapshot, or an item's spec/plan links not resolved to document status.
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/specs/shop.md").write_text("# Shop\n", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        run_cli(self.root, "link", "OMI-1", "spec", "docs/specs/shop.md")
        run_cli(self.root, "link", self.t1, "branch", "task/x")
        snap = snapshot(self.conn)
        self.assertEqual([d["path"] for d in snap["documents"]], ["docs/specs/shop.md"])
        self.assertNotIn("content", snap["documents"][0])
        docs = item_detail(self.conn, self.t1)["documents"]   # the parent's link shows on the child
        self.assertEqual([(d["path"], d["status"]) for d in docs], [("docs/specs/shop.md", "draft")])
        self.assertEqual(item_detail(self.conn, "OMI-1")["documents"], docs)

    def test_design_link_resolves_to_its_feature_folder(self):
        # Catches: a design link to a file inside docs/design/<feature> shown "not synced" though the folder is synced.
        (self.root / "docs/design/f").mkdir(parents=True)
        (self.root / "docs/design/f/screen.html").write_text("<p>a</p>", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        run_cli(self.root, "link", self.t1, "design", "docs/design/f/screen.html")
        run_cli(self.root, "link", "OMI-1", "design", "docs/design/f/other.html")
        docs = item_detail(self.conn, self.t1)["documents"]
        self.assertEqual([(d["kind"], d["path"], d["status"]) for d in docs], [("design", "docs/design/f", "draft")])

    def test_readonly(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.conn.execute("UPDATE items SET title='x'")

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
        snap = snapshot(self.conn)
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
        got = {f["key"]: f for f in snapshot(self.conn)["findings"]}
        self.assertEqual(set(got), {"F-1", "F-2"})
        self.assertEqual(got["F-1"]["status"], "open")
        self.assertEqual(got["F-2"]["status"], "planned")
        self.assertEqual(got["F-2"]["found_in"], self.t1)
        self.assertEqual(got["F-2"]["fixed_by"], self.t3)
        self.assertIsNone(got["F-1"]["fixed_by"])
        self.assertEqual(set(got["F-1"]), {"key", "status", "severity", "repo", "file", "line_start", "line_end",
                                           "text", "found_in", "fixed_by", "created_at"})

    def test_items_match_cli(self):
        cli = {i["key"]: i for i in run_cli_json(self.root, "list")}
        got = self.items()
        self.assertEqual(set(cli), set(got))
        for key, expected in cli.items():
            self.assertEqual({k: got[key][k] for k in expected}, expected)

    def test_items_carry_level(self):
        run_cli(self.root, "edit", self.t1, "--level", "low", "--risk", "high")
        got = self.items()
        self.assertEqual((got[self.t1]["level"], got[self.t1]["effective_level"]), ("low", "low"))
        self.assertEqual((got[self.t2]["level"], got[self.t2]["effective_level"]), (None, "medium"))
        detail = item_detail(self.conn, self.t1)
        self.assertEqual(detail["effective_level"], "low")
        self.assertIn("skills", detail["runs"][0])

    def test_item_detail(self):
        detail = item_detail(self.conn, self.t1)
        for field in ("body", "history", "runs", "totals", "findings"):
            self.assertIn(field, detail)
        with self.assertRaises(BoardError):
            item_detail(self.conn, "OMI-999")


if __name__ == "__main__":
    unittest.main()
