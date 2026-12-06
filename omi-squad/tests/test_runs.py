"""dispatch, resume and collect against the fake Docker: real git jobs, scripted agent, real board."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_squad import FakeSquad
from helpers import git
from omi_squad import runs
from omi_squad.config import InfraError, SquadError


class Report(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "report.md"

    def tearDown(self):
        self._tmp.cleanup()

    def test_report_parsing(self):
        cases = {
            "done": ("Status: DONE\nRulings: Ruling: used a map — simpler — none\nRuling: skip F-3 too wide\n",
                     {"status": "DONE", "rulings": ["Ruling: used a map — simpler — none", "Ruling: skip F-3 too wide"],
                      "skips": ["F-3"], "question": ""}),
            "decision": ("Status: NEEDS_DECISION\nRulings: none\nQuestion: which table? I suggest orders.\n",
                         {"status": "NEEDS_DECISION", "rulings": [], "skips": [],
                          "question": "which table? I suggest orders."}),
            "empty": ("", {"status": None, "rulings": [], "skips": [], "question": ""}),
            "bad status": ("Status: FINISHED\n", {"status": None, "rulings": [], "skips": [], "question": ""}),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name):
                self.path.write_text(text, encoding="utf-8")
                self.assertEqual(runs.read_report(self.path), expected)
        self.path.unlink()
        self.assertIsNone(runs.read_report(self.path)["status"])


class Runs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        self.board, self.sq = self.fake.board, self.fake.sq

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def dispatch(self, key="OMI-2"):
        return runs.dispatch(self.sq, self.board, key, "engineer", None, None)

    def test_dispatch_happy_path(self):
        outcome = self.dispatch()
        self.assertEqual(outcome, runs.Outcome("ok", ""))
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["assignee"]), ("running", "eng-1"))
        runs_list = self.board.call("agent-run", "list", "OMI-2")
        self.assertEqual(len(runs_list["runs"]), 1)
        self.assertEqual(runs_list["totals"]["cost_usd"], 0.055)
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertEqual(state["engineer_session"], "s-1")
        self.assertEqual(state["base_sha"], git(self.fake.host, "rev-parse", "develop"))
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))
        summary = (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8")
        self.assertIn("- a.go", summary)
        hub = self.sq.root / ".omi" / "squad" / "hub" / "sandbox--api.git"
        self.assertIn("task/OMI-2", git(hub, "branch"))
        argv = self.fake.harness_argvs()[0]
        self.assertIn("--model", argv)
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        agents = (self.fake.slot_dir("eng-1") / ".claude" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("engineer", agents.lower())
        self.assertTrue((self.fake.slot_dir("eng-1") / ".omi" / "omi-setting.json").exists())

    def test_slot_config_keeps_only_apps_of_the_repo(self):
        path = self.sq.root / ".omi" / "omi-setting.json"
        setting = json.loads(path.read_text(encoding="utf-8"))
        setting["skills"]["apps"].append({"path": "sandbox/api/sub", "stack": "python"})
        setting["skills"]["apps"].append({"path": "sandbox/api-x", "stack": "python"})
        setting["skills"]["other"] = 1
        path.write_text(json.dumps(setting), encoding="utf-8")
        runs.prepare_slot(self.sq, "eng-1", "sandbox/api", "OMI-2")
        copy = json.loads((self.fake.slot_dir("eng-1") / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual([a["path"] for a in copy["skills"]["apps"]], ["sandbox/api", "sandbox/api/sub"])
        self.assertEqual(copy["skills"]["other"], 1)
        self.assertEqual(copy["version"], 1)

    def test_overrides_model_and_effort(self):
        runs.dispatch(self.sq, self.board, "OMI-2", "engineer-deep", "haiku", "low")
        argv = self.fake.harness_argvs()[0]
        self.assertEqual(argv[argv.index("--model") + 1], "haiku")
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertEqual(self.board.call("agent-run", "list", "OMI-2")["runs"][0]["profile"], "engineer-deep")

    def test_dispatch_checks_design_on_the_board(self):
        # Catches: a task built from a design the user never approved.
        design = self.sq.root / "docs" / "design" / "users"
        design.mkdir(parents=True)
        (design / "list.html").write_text("<p>users</p>\n", encoding="utf-8")
        self.board.call("link", "OMI-2", "design", "docs/design/users/list.html")
        with self.assertRaises(SquadError) as ctx:
            self.dispatch("OMI-2")
        self.assertEqual(str(ctx.exception), "OMI-2: design not approved: omi_board.py doc approve docs/design/users")
        self.assertEqual(self.board.show("OMI-2")["stage"], "ready")
        self.assertEqual(self.fake.harness_argvs(), [])
        self.board.call("doc", "approve", "docs/design/users")
        self.assertEqual(self.dispatch("OMI-2"), runs.Outcome("ok", ""))
        self.assertTrue((self.fake.runs("OMI-2") / "context" / "design" / "users" / "list.html").exists())

    def test_dispatch_checks_design_once(self):
        # Catches: a UI dispatch running the design check (doc sync + doc show) twice.
        with mock.patch.object(runs.packet, "check_design") as check:
            self.dispatch("OMI-2")
        self.assertEqual(check.call_count, 1)

    def test_dispatch_lock_conflict_changes_nothing(self):
        self.board.lock("OMI-3")   # holds shared.go
        with self.assertRaises(SquadError) as ctx:
            self.dispatch("OMI-2")
        self.assertIn("shared.go (OMI-3)", str(ctx.exception))
        self.assertEqual(self.board.show("OMI-2")["stage"], "ready")
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))
        self.assertEqual(self.fake.harness_argvs(), [])

    def test_harness_no_json(self):
        # Review Focus 5: a killed run stops with a reason, and collect can replay it without double counting.
        self.fake.agent = lambda slot, argv, cwd: "Killed"
        outcome = self.dispatch()
        self.assertEqual(outcome.kind, "infra")
        self.assertIn("no JSON", outcome.detail)
        self.assertTrue(list(self.fake.runs("OMI-2").glob("run-*.json")))
        self.assertEqual(runs.collect(self.sq, self.board, "OMI-2").kind, "infra")
        self.assertEqual(len(self.board.call("agent-run", "list", "OMI-2")["runs"]), 1)

    def test_missing_report_blocks(self):
        # Review Focus 5
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n"}, status=None)
        outcome = self.dispatch()
        self.assertEqual(outcome, runs.Outcome("blocked", "engineer wrote no valid report.md"))

    def test_needs_decision(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="which table?")
        outcome = self.dispatch()
        self.assertEqual(outcome, runs.Outcome("needs_decision", "which table?"))
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")

    def test_skip_releases_finding(self):
        key = self.board.finding("add", "--repo", "sandbox/api", "--file", "a.go", "--line", "1",
                                 "--severity", "nit", "--text", "name")["keys"][0]
        self.fake.agent = self.fake.agent_writes({"a.go": "y\n"}, rulings=[f"Ruling: skip {key} too wide"])
        self.assertEqual(self.dispatch().kind, "ok")
        self.assertEqual(self.board.finding("show", key)["status"], "open")

    def test_resume_uses_session(self):
        self.dispatch()
        message = self.fake.runs("OMI-2") / "fix-1.md"
        message.write_text("rename x\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        argv = self.fake.harness_argvs()[-1]
        self.assertIn("--resume", argv)
        self.assertEqual(argv[argv.index("--resume") + 1], "s-1")
        self.assertEqual(len(self.board.call("agent-run", "list", "OMI-2")["runs"]), 2)
        hub = self.sq.root / ".omi" / "squad" / "hub" / "sandbox--api.git"
        self.assertEqual(git(hub, "log", "--format=%s", "develop..task/OMI-2").splitlines(),
                         ["feat: OMI-2", "feat: OMI-2"])

    def test_report_is_fresh_each_run(self):
        # Catches: an old DONE report read again after a resume that wrote none.
        self.dispatch()
        self.fake.agent = self.fake.agent_writes({}, status=None)
        outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "blocked")

    def test_cli_collect_exit_codes(self):
        from helpers import run_cli
        self.dispatch()
        code, out, err = run_cli(self.sq.root, "collect", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 ok"), err)
        (self.fake.runs("OMI-2") / "report.md").write_text("Status: BLOCKED\nQuestion: no db\n", encoding="utf-8")
        code, out, err = run_cli(self.sq.root, "collect", "OMI-2", "--json")
        self.assertEqual(code, 10)
        self.assertEqual(json.loads(out), {"key": "OMI-2", "kind": "blocked", "detail": "no db"})

    def test_collect_idempotent(self):
        self.dispatch()
        self.assertEqual(runs.collect(self.sq, self.board, "OMI-2").kind, "ok")
        self.assertEqual(len(self.board.call("agent-run", "list", "OMI-2")["runs"]), 1)
        state = json.loads((self.fake.runs("OMI-2") / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["recorded"]), 1)

    def test_run_recorded_at_start(self):
        seen = []
        agent = self.fake.agent

        def watching(slot, argv, cwd):
            seen.extend(self.board.call("agent-run", "list", "OMI-2")["runs"])
            return agent(slot, argv, cwd)
        self.fake.agent = watching
        self.dispatch()
        profile = self.sq.profiles["engineer"]
        self.assertEqual(len(seen), 1)
        self.assertEqual({k: seen[0][k] for k in ("outcome", "model", "effort", "slot")},
                         {"outcome": "running", "model": profile["model"], "effort": profile["effort"],
                          "slot": "eng-1"})

    def test_run_ends_with_the_model_id(self):
        self.dispatch()
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual(rows[0]["model"], "claude-sonnet-5-5")

    def test_run_finished_in_same_row(self):
        self.dispatch()
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        runs.collect(self.sq, self.board, "OMI-2")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual(len(rows), 2)
        self.assertEqual([(r["outcome"], r["cost_usd"]) for r in rows], [("ok", 0.055), ("ok", 0.055)])

    def test_old_run_file_without_run_id(self):
        folder = self.fake.runs("OMI-2")
        folder.mkdir(parents=True, exist_ok=True)
        meta = {"profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "slot": "eng-1", "role": "engineer"}
        from fake_squad import result_json
        (folder / "run-1.json").write_text(json.dumps({"meta": meta, "stdout": result_json()}), encoding="utf-8")
        runs.collect(self.sq, self.board, "OMI-2")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["outcome"], r["cost_usd"]) for r in rows], [("ok", 0.055)])

    def test_failed_run_ends_error(self):
        # Catches: a run row left "running" forever when the slot fails before the harness writes run-<n>.json.
        with mock.patch.object(runs, "prepare_slot", side_effect=InfraError("prepare failed")):
            with self.assertRaises(InfraError):
                self.dispatch()
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["outcome"] for r in rows], ["error"])
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))


if __name__ == "__main__":
    unittest.main()
