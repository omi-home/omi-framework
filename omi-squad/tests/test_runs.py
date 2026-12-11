"""dispatch, resume and collect against the fake Docker: real git jobs, scripted agent, real board."""
import contextlib
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from fake_squad import FakeSquad, add_account
from helpers import STREAM_LIMIT
from helpers import git
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness
from omi_squad import pipeline, runs
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain.errors import InfraError, SquadError
REAL_EXEC = DockerContainers.exec_   # captured before FakeSquad patches DockerContainers.exec_
REAL_RUN = docker_cli.run     # likewise: FakeSquad replaces cli.run per test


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
        self.envs = []   # (argv, env) of every exec_
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, *, env=None, **kwargs):
            self.envs.append((list(argv), env))
            return fake_exec(_c, slot, argv, **kwargs)
        self._exec = mock.patch.object(DockerContainers, "exec_", exec_)
        self._exec.start()

    def tearDown(self):
        self._exec.stop()
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def add_account(self, name, secret, *flags):
        add_account(self.sq.root, name, secret, *flags)

    def harness_env(self):
        return [env for argv, env in self.envs if argv[0] == "claude"][-1]

    def dispatch(self, key="OMI-2"):
        return runs.dispatch(self.sq, self.board, key, "engineer", None, None)

    def test_dispatch_happy_path(self):
        outcome = self.dispatch()
        self.assertEqual(outcome, runs.Outcome("ok", ""))
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["assignee"]), ("running", "engineer"))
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
        workspace = self.fake.slot_dir(self.fake.cname("omi-2-ws-engineer-sonnet-medium"))
        agents = (workspace / ".claude" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("engineer", agents.lower())
        self.assertTrue((workspace / ".omi" / "omi-setting.json").exists())

    def test_agent_step_runs_in_profile_container(self):
        # Catches: a step run in a slot container, left running, or recorded under a seat number.
        runs.dispatch(self.sq, self.board, "OMI-2", "engineer", "claude-sonnet-5-5", None)
        name = self.fake.cname("omi-2-ws-engineer-sonnet-5-5-medium")
        self.assertEqual({slot for slot, argv in self.fake.calls if argv[0] == "claude"}, {name})
        self.assertEqual(self.fake.docker.named("stop"), [["docker", "stop", name]])
        self.assertEqual(self.fake.docker.running, set())
        self.assertEqual(self.board.call("agent-run", "list", "OMI-2")["runs"][0]["slot"], "engineer")
        self.assertEqual(self.board.show("OMI-2")["assignee"], "engineer")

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

    def harness_stderr(self, stderr):
        """Every harness exec_ from now on also prints `stderr` (a function of argv, or text)."""
        inner = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            result = inner(_c, slot, argv, **kwargs)
            if argv[0] == "claude":
                result.stderr = stderr(argv) if callable(stderr) else stderr
            return result
        patch = mock.patch.object(DockerContainers, "exec_", exec_)
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_json_keeps_harness_stderr(self):
        # Catches: a run that died before its JSON result stopping `infra` with no hint why.
        self.fake.agent = lambda slot, argv, cwd: ""
        self.harness_stderr("x" * 3000 + "Error: Invalid API key")
        outcome = self.dispatch()
        self.assertEqual(outcome.kind, "infra")
        self.assertIn("Invalid API key", outcome.detail)
        run_file = json.loads(next(self.fake.runs("OMI-2").glob("run-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(len(run_file["stderr"]), 2000)
        self.assertTrue(run_file["stderr"].endswith("Invalid API key"))
        self.assertIn("Invalid API key", runs.collect(self.sq, self.board, "OMI-2").detail)

    def test_stderr_on_the_stop_line_is_one_line(self):
        # Catches: a multi-line stderr breaking the one-line-per-stop output main reads.
        self.fake.agent = lambda slot, argv, cwd: ""
        self.harness_stderr("Error: boom\n  at x\n\n  at y\n")
        outcome = self.dispatch()
        self.assertIn("stderr: Error: boom at x at y", outcome.detail)
        self.assertNotIn("\n", outcome.detail)
        run_file = json.loads(next(self.fake.runs("OMI-2").glob("run-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(run_file["stderr"], "Error: boom\n  at x\n\n  at y\n")

    def test_resume_of_a_missing_session_starts_fresh(self):
        # Catches: `fix` stopping infra forever when the session's volume is gone (clean, a new machine).
        self.dispatch()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("rename x\n", encoding="utf-8")
        works = self.fake.agent_writes({"b.go": "package a\n"}, session="s-2")
        self.fake.agent = lambda slot, argv, cwd: "" if "--resume" in argv else works(slot, argv, cwd)
        self.harness_stderr(lambda argv: "No conversation found with session ID: s-1" if "--resume" in argv else "")
        outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        fresh = self.fake.harness_argvs()[-1]
        self.assertNotIn("--resume", fresh)
        self.assertIn("/runs/OMI-2/task.md", " ".join(fresh))
        self.assertIn("/runs/OMI-2/fix-1.md", " ".join(fresh))
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["engineer_session"], "s-2")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["outcome"] for r in rows], ["ok", "error", "ok"])

    def test_resume_falls_back_only_once(self):
        self.dispatch()
        self.fake.agent = lambda slot, argv, cwd: ""
        self.harness_stderr("No conversation found with session ID: s-1")
        outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "infra")
        self.assertEqual(len(self.fake.harness_argvs()), 3)   # dispatch, resume, one fresh run

    def test_resume_without_session_starts_fresh(self):
        # Catches: `fix` after `clean --all` cleared the session stopping infra instead of starting over.
        self.dispatch()
        state = runs.load_state(self.sq.root, "OMI-2")
        state["engineer_session"] = None
        runs.save_state(self.sq.root, "OMI-2", state)
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"}, session="s-2")
        outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        self.assertNotIn("--resume", self.fake.harness_argvs()[-1])

    def test_missing_report_is_no_report_not_blocked(self):
        # Catches: collect moving the item to blocked before the pipeline gets its one nudge to write the report.
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n"}, status=None)
        outcome = self.dispatch()
        self.assertEqual(outcome, runs.Outcome("no_report", "engineer wrote no valid report.md"))
        self.assertNotEqual(self.board.show("OMI-2")["status"], "blocked")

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

    def test_resume_passes_the_picked_effort(self):
        # Catches: a resumed round carrying the previous round's effort (or the CLI default) instead of the
        # picked profile's, in the resume argv or in the files written before the run. `engineer-deep` is high;
        # the recorded argv is the real adapter's.
        runs.dispatch(self.sq, self.board, "OMI-2", "engineer-deep", None, None)
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        seen = {}
        real_resume, real_files = claudecode.resume_cmd, claudecode.files_for

        def resume_cmd(session_id, message_file, role, *args):
            seen["resume"] = args
            return real_resume(session_id, message_file, role, *args)

        def files_for(role, account, rules, model, *args):
            seen["files"] = args
            return real_files(role, account, rules, model, *args)

        with mock.patch.object(claudecode, "resume_cmd", resume_cmd), \
                mock.patch.object(claudecode, "files_for", files_for):
            outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        self.assertEqual(seen["resume"], ("high",))
        self.assertEqual(seen["files"], ("high",))
        argv = self.fake.harness_argvs()[-1]
        self.assertIn("--resume", argv)
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertNotIn("--model", argv)

    def test_report_is_fresh_each_run(self):
        # Catches: an old DONE report read again after a resume that wrote none.
        self.dispatch()
        self.fake.agent = self.fake.agent_writes({}, status=None)
        outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "no_report")

    def test_cli_collect_exit_codes(self):
        from helpers import run_cli
        self.dispatch()
        code, out, err = run_cli(self.sq.root, "collect", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 ok"), err)
        (self.fake.runs("OMI-2") / "report.md").write_text("Status: BLOCKED\nQuestion: no db\n", encoding="utf-8")
        code, out, err = run_cli(self.sq.root, "collect", "OMI-2", "--json")
        self.assertEqual(code, 10)
        self.assertEqual(json.loads(out), {"key": "OMI-2", "kind": "blocked", "detail": "no db"})

    def test_cli_collect_no_report_prints_blocked_and_blocks(self):
        # Catches: `collect OMI-n` (a caller other than the pipeline) printing no_report and leaving the item
        # in-progress/running, so _finish never stops its containers or syncs the hubs.
        from helpers import run_cli
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n"}, status=None)
        outcome = self.dispatch()
        self.assertEqual(outcome.kind, "no_report")
        self.assertNotEqual(self.board.show("OMI-2")["status"], "blocked")   # collect itself does not move it
        code, out, err = run_cli(self.sq.root, "collect", "OMI-2")
        self.assertEqual((code, out.strip()), (10, "OMI-2 blocked: engineer wrote no valid report.md"), err)
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")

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
                          "slot": "engineer"})

    def test_run_records_account(self):
        self.dispatch()
        self.assertEqual(self.board.call("agent-run", "list", "OMI-2")["runs"][0]["account"], "A")
        meta = json.loads((self.fake.runs("OMI-2") / "run-1.json").read_text(encoding="utf-8"))["meta"]
        self.assertEqual(meta["account"], "A")
        self.assertEqual(self.harness_env(), {"CLAUDE_CODE_OAUTH_TOKEN": "tok-A"})
        self.assertNotIn("tok-A", json.dumps(meta))
        self.assertTrue(all(env is None for argv, env in self.envs if argv[0] != "claude"))   # jobs get no secret

    def test_resume_picks_again(self):
        self.dispatch()
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("squad-config", "account", "rest", "A", "--until", "2999-01-01T00:00:00Z", "--error", "limit")
        runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual([r["account"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]], ["A", "B"])
        self.assertEqual(self.harness_env(), {"CLAUDE_CODE_OAUTH_TOKEN": "tok-B"})

    def test_pinned_api_account(self):
        self.add_account("ds", "sk-ds", "--kind", "api", "--protocol", "anthropic-messages",
                         "--base-url", "https://api.deepseek.com/anthropic")
        self.board.call("squad-config", "account", "models", "ds", "--add", "deepseek-chat", "--fast", "deepseek-chat")
        self.board.call("squad-config", "profile", "add", "engineer-ds", "--role", "engineer", "--model",
                        "deepseek-chat", "--effort", "medium", "--account", "ds")
        self.sq = settings_file.load(self.sq.root)
        runs.dispatch(self.sq, self.board, "OMI-2", "engineer-ds", None, None)
        env = self.harness_env()
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://api.deepseek.com/anthropic")
        self.assertEqual((env["ANTHROPIC_AUTH_TOKEN"], env["CLAUDE_CODE_OAUTH_TOKEN"]), ("sk-ds", ""))
        self.assertEqual(self.board.call("agent-run", "list", "OMI-2")["runs"][0]["account"], "ds")

    def test_no_account_starts_nothing(self):
        # Catches: a run row or a slot left behind when no account is ready.
        self.board.call("squad-config", "account", "rest", "A", "--until", "2999-01-01T00:00:00Z", "--error", "limit")
        outcome = self.dispatch()
        self.assertEqual(outcome.kind, "quota")
        self.assertTrue(outcome.detail.startswith("every subscription resting until 2999-01-01"), outcome.detail)
        self.assertEqual(self.board.call("agent-run", "list", "OMI-2")["runs"], [])
        self.assertEqual(self.fake.harness_argvs(), [])
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))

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

    def other_harness(self, stack=None):
        """A second adapter "other" (Claude Code's behaviour, its own fresh argv marker), registered until the test
        ends, and every pick on it until `stack` closes when given, else until the test ends."""
        enter = stack.enter_context if stack else self.enterContext
        other = types.SimpleNamespace(**{k: getattr(claudecode, k) for k in dir(claudecode) if not k.startswith("_")})
        other.NAME = "other"
        other.build_cmd = lambda packet, role, model, effort: [*claudecode.build_cmd(packet, role, model, effort),
                                                               "--other"]
        other.resume_cmd = mock.Mock(side_effect=claudecode.resume_cmd)
        other.can_resume = lambda account: True
        self.enterContext(mock.patch.dict(harness.ADAPTERS, {"other": other}))
        for name in ("pick", "pick_for"):
            real = getattr(self.board, name)
            enter(mock.patch.object(self.board, name, lambda *a, real=real: {**real(*a), "harness": "other"}))
        return other

    def test_resume_not_across_harnesses(self):
        # Catches: a fix round on another harness resuming with the last harness's session id.
        self.dispatch()
        self.assertEqual(runs.last_run(self.sq, "OMI-2", "engineer")["harness"], "claudecode")
        other = self.other_harness()
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"}, session="o-1")
        outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        argv = self.fake.harness_argvs()[-1]
        self.assertIn("--other", argv)
        self.assertNotIn("--resume", argv)
        self.assertIn("/runs/OMI-2/fix-1.md", " ".join(argv))
        other.resume_cmd.assert_not_called()
        self.assertEqual(runs.last_run(self.sq, "OMI-2", "engineer")["harness"], "other")

    def test_engineer_on_opencode(self):
        # Catches: an OpenCode pick run with Claude Code's argv, stdin, env or files.
        self.add_account("gw", "sk-gw", "--kind", "api", "--protocol", "openai-chat", "--base-url", "https://gw/v1")
        self.board.call("squad-config", "account", "models", "gw", "--add", "m1")
        self.board.call("squad-config", "profile", "add", "engineer-oc", "--role", "engineer", "--model", "m1",
                        "--effort", "medium", "--account", "gw", "--harness", "opencode")
        self.sq = settings_file.load(self.sq.root)
        written = []
        with mock.patch.object(DockerContainers, "write_file", lambda _c, name, path, text: written.append(path)):
            outcome = runs.dispatch(self.sq, self.board, "OMI-2", "engineer-oc", None, None)
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        argv, env = [(a, e) for a, e in self.envs if a[0] == "opencode"][-1]
        self.assertNotIn("-i", argv)
        self.assertIn("OPENCODE_API_KEY", env)
        self.assertIn("/opt/omi/opencode/engineer/opencode/opencode.json", written)
        row = self.board.call("agent-run", "list", "OMI-2")["runs"][0]
        self.assertEqual((row["harness"], row["input_tokens"]), ("opencode", 2700))

    def test_profile_switched_to_other_harness_gets_new_container(self):
        # Catches: a profile renamed onto another harness reusing the old harness's container (its image and home).
        self.add_account("gw", "sk-gw", "--kind", "api", "--protocol", "openai-chat", "--base-url", "https://gw/v1")
        self.board.call("squad-config", "account", "models", "gw", "--add", "m1")
        self.board.call("squad-config", "profile", "add", "engineer-x", "--role", "engineer", "--model", "sonnet",
                        "--effort", "medium", "--account", "A")
        names = []
        real = DockerContainers.ensure

        def ensure(_c, owner, display, **kwargs):
            names.append(display)
            return real(_c, owner, display, **kwargs)
        with mock.patch.object(DockerContainers, "ensure", ensure):
            self.assertEqual(runs.dispatch(self.sq, self.board, "OMI-2", "engineer-x", None, None).kind, "ok")
            self.board.call("squad-config", "profile", "remove", "engineer-x")
            self.board.call("squad-config", "profile", "add", "engineer-x", "--role", "engineer", "--model", "m1",
                            "--effort", "medium", "--account", "gw", "--harness", "opencode")
            self.sq = settings_file.load(self.sq.root)
            self.assertEqual(runs.dispatch(self.sq, self.board, "OMI-2", "engineer-x", None, None).kind, "ok")
        self.assertEqual(len(names), 2)
        self.assertNotEqual(names[0], names[1])
        self.assertEqual(names[1], "engineer-x-m1-medium-opencode")

    def test_old_session_without_harness_not_resumed_on_other_harness(self):
        # Catches: a session from a run file older than the adapter split (no harness: Claude Code's) resumed by
        # another harness.
        folder = self.fake.runs("OMI-2")
        folder.mkdir(parents=True, exist_ok=True)
        meta = {"profile": "engineer", "model": "sonnet", "effort": "medium", "slot": "engineer", "role": "engineer"}
        from fake_squad import result_json
        (folder / "run-1.json").write_text(json.dumps({"meta": meta, "stdout": result_json()}), encoding="utf-8")
        runs.collect(self.sq, self.board, "OMI-2")
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["engineer_session"], "s-1")
        other = self.other_harness()
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"}, session="o-1")
        self.assertEqual(runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md").kind, "ok")
        self.assertNotIn("--resume", self.fake.harness_argvs()[-1])
        self.assertIn("--other", self.fake.harness_argvs()[-1])
        other.resume_cmd.assert_not_called()

    def test_session_harness_kept_with_the_session(self):
        # Catches: a later run on another harness that left no session (the stored one stays Claude Code's) making
        # the resume check and the transcript cleanup use that other harness.
        self.dispatch()
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertEqual((state["engineer_session"], state["engineer_session_harness"]), ("s-1", "claudecode"))
        with contextlib.ExitStack() as stack:
            self.other_harness(stack)
            self.fake.agent = lambda slot, argv, cwd: ""   # fails before any session exists
            self.assertEqual(runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md").kind, "infra")
        self.assertEqual(runs.last_run(self.sq, "OMI-2", "engineer")["harness"], "other")
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertEqual((state["engineer_session"], state["engineer_session_harness"]), ("s-1", "claudecode"))
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        self.assertEqual(runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-2.md").kind, "ok")
        self.assertIn("--resume", self.fake.harness_argvs()[-1])   # the Claude Code session goes on
        with mock.patch.object(DockerContainers, "on_home") as on_home:
            pipeline._cleanup(self.sq, self.board, "OMI-2")
        self.assertEqual(on_home.call_args.args[-1], "claudecode")
        self.assertEqual(on_home.call_args.args[1][-1], f"rm -f {claudecode.transcript_glob('s-1')}")

    def test_record_old_run_without_harness(self):
        # Catches: a run file written before the adapter split (meta without harness) failing collect.
        folder = self.fake.runs("OMI-2")
        folder.mkdir(parents=True, exist_ok=True)
        meta = {"profile": "engineer", "model": "sonnet", "effort": "medium", "slot": "engineer", "role": "engineer"}
        from fake_squad import result_json
        (folder / "run-1.json").write_text(json.dumps({"meta": meta, "stdout": result_json()}), encoding="utf-8")
        with mock.patch.object(claudecode, "parse_result", wraps=claudecode.parse_result) as parse:
            runs.collect(self.sq, self.board, "OMI-2")
        parse.assert_called()
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["outcome"], r["cost_usd"]) for r in rows], [("ok", 0.055)])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["engineer_session"], "s-1")

    def test_rules_written_every_run(self):
        # Catches: the role's rules missing from a run that goes on in the workspace as it is (usage limit resume).
        add_account(self.sq.root, "B", "tok-B", "--kind", "subscription")
        works = self.fake.agent
        self.fake.agent = lambda slot, argv, cwd: (STREAM_LIMIT if self.harness_env()["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-A"
                                                   else works(slot, argv, cwd))
        written, real = [], DockerContainers.write_file

        def write_file(_c, name, path, text):
            written.append(path)
            return real(_c, name, path, text)
        with mock.patch.object(DockerContainers, "write_file", write_file):
            self.assertEqual(self.dispatch().kind, "ok")
        self.assertEqual(len(self.fake.harness_argvs()), 2)
        self.assertIn("--resume", self.fake.harness_argvs()[1])   # went on without a new prepare
        rules = list(claudecode.files_for("engineer", {}, "", "sonnet", "medium"))
        self.assertEqual([p for p in written if p in rules], rules * 2)

    def test_failed_run_ends_error(self):
        # Catches: a run row left "running" forever when the slot fails before the harness writes run-<n>.json.
        with mock.patch.object(runs, "prepare_slot", side_effect=InfraError("prepare failed")):
            with self.assertRaises(InfraError):
                self.dispatch()
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["outcome"] for r in rows], ["error"])
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))

    def test_harness_timeout_ends_stalled(self):
        # Catches: a hung agent run waiting forever instead of stopping (and its container/slot left held).
        # The timeout must travel the real DockerContainers.exec_/cli.run path: patching exec_ itself would skip
        # cli.run's wrapping of TimeoutExpired, which is how the stalled stop was lost. So the harness
        # goes through the real exec_ (captured at import, before the fake patches DockerContainers.exec_) and the
        # real cli.run restored just around it (the container lifecycle keeps the fake's run), with
        # subprocess.run (the layer cli.run sits on) raising TimeoutExpired only for the harness argv;
        # board calls share that module, so anything else delegates to the real run.
        import subprocess
        seen, real_subprocess_run = [], subprocess.run

        def harness_exec(_c, slot, argv, **kwargs):
            if argv[0] != "claude":
                return self.fake.exec_(slot, argv, **kwargs)
            seen.append(kwargs.get("timeout"))
            return REAL_EXEC(_c, slot, argv, **kwargs)

        def subprocess_run(argv, **kwargs):
            if argv[0] == "docker" and "claude" in argv:
                raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
            if argv[0] == "docker":   # the fake's container lifecycle, with only its own kwargs
                return self.fake.docker(argv, input=kwargs.get("input"), check=kwargs.get("check", True),
                                        timeout=kwargs.get("timeout"), env=kwargs.get("env"))
            return real_subprocess_run(argv, **kwargs)
        self.assertEqual(runs.AGENT_RUN_SECONDS, 60 * 60)
        with mock.patch.object(DockerContainers, "exec_", harness_exec), \
                mock.patch.object(docker_cli, "run", REAL_RUN), \
                mock.patch.object(docker_cli.subprocess, "run", subprocess_run):
            outcome = self.dispatch()
        self.assertEqual(seen, [runs.AGENT_RUN_SECONDS])
        self.assertEqual(outcome.kind, "stalled")
        self.assertIn("engineer run passed 60 min with no result; see /runs/OMI-2", outcome.detail)
        name = self.fake.cname("omi-2-ws-engineer-sonnet-medium")
        self.assertIn(["docker", "stop", name], self.fake.docker.named("stop"))
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["outcome"] for r in rows], ["error"])
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))

    def test_stalled_run_writes_its_last_output(self):
        # Catches: the stalled stop telling main to read the run's last output in /runs/<key> while nothing is
        # written there (the partial stdout/stderr of the timed-out call was dropped).
        inner = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            if argv[0] == "claude":
                raise docker_cli.DockerTimeout("docker exec timed out after 3600 s",
                                           stdout='{"type": "assistant"}\n', stderr="still running\n")
            return inner(_c, slot, argv, **kwargs)
        with mock.patch.object(DockerContainers, "exec_", exec_):
            outcome = self.dispatch()
            second = self.dispatch()
        self.assertEqual(outcome.kind, "stalled")
        self.assertIn("see /runs/OMI-2/stalled-1.log", outcome.detail)
        log = self.fake.runs("OMI-2") / "stalled-1.log"
        self.assertEqual(log.read_text(encoding="utf-8"), '{"type": "assistant"}\nstill running\n')
        self.assertIn("see /runs/OMI-2/stalled-2.log", second.detail)
        self.assertTrue((self.fake.runs("OMI-2") / "stalled-2.log").exists())
        self.assertEqual(log.read_text(encoding="utf-8"), '{"type": "assistant"}\nstill running\n')   # not overwritten


class Levels(unittest.TestCase):
    """Without --profile a task runs on the first profile of its level that can run."""
    setUp, tearDown, add_account, harness_env = Runs.setUp, Runs.tearDown, Runs.add_account, Runs.harness_env

    def profile(self, name, level, model="sonnet", account=None, role="engineer"):
        if name == "engineer-low":   # the default low engineer: replaced by this one
            self.board.call("squad-config", "profile", "remove", "engineer-low")
        self.board.call("squad-config", "profile", "add", name, "--role", role, "--model", model, "--effort", "low",
                        "--level", level, *(["--account", account] if account else []))
        self.sq = settings_file.load(self.sq.root)

    def rows(self):
        return [(r["profile"], r["account"]) for r in self.board.call("agent-run", "list", "OMI-2")["runs"]]

    def model(self, argv):
        return argv[argv.index("--model") + 1] if "--model" in argv else None

    def test_low_task_runs_on_the_low_profile(self):
        # Catches: a low task dispatched on the medium default profile, or the run not naming the profile it used.
        self.profile("engineer-low", "low", model="haiku")
        self.board.call("edit", "OMI-2", "--level", "low")
        self.assertEqual(runs.dispatch(self.sq, self.board, "OMI-2", None, None, None).kind, "ok")
        self.assertEqual(self.model(self.fake.harness_argvs()[0]), "haiku")
        self.assertEqual(self.rows(), [("engineer-low", "A")])
        meta = json.loads((self.fake.runs("OMI-2") / "run-1.json").read_text(encoding="utf-8"))["meta"]
        self.assertEqual((meta["profile"], meta["level"]), ("engineer-low", "low"))

    def test_profile_option_overrides_the_level(self):
        # Catches: `run --profile P` ignored for a task whose level picks another profile.
        self.profile("engineer-low", "low", model="haiku")
        self.board.call("edit", "OMI-2", "--level", "low")
        runs.dispatch(self.sq, self.board, "OMI-2", "engineer-deep", None, None)
        self.assertEqual(self.model(self.fake.harness_argvs()[0]), "opus")
        self.assertEqual(self.rows(), [("engineer-deep", "A")])

    def test_no_profile_of_the_level_can_run_is_quota(self):
        # Catches: a task moved to another level's profile when its own level has none that can run.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.profile("engineer-low", "low", model="haiku", account="B")
        self.board.call("squad-config", "account", "edit", "B", "--disable")
        self.board.call("edit", "OMI-2", "--level", "low")
        outcome = runs.dispatch(self.sq, self.board, "OMI-2", None, None, None)
        self.assertEqual(outcome, runs.Outcome("quota", "no engineer profile of level low can run; "
                                                        "engineer-low: account off"))
        self.assertEqual(self.rows(), [])

    def test_fix_round_repicks_in_the_level_when_its_profile_cannot_run(self):
        # Catches: a fix round stopping quota while another profile of the task's level can run.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.profile("engineer-b", "medium", account="B")
        self.board.call("squad-config", "profile", "move", "engineer-b", "1")
        self.board.call("edit", "OMI-2", "--level", "medium")
        self.assertEqual(runs.dispatch(self.sq, self.board, "OMI-2", None, None, None).kind, "ok")
        self.board.call("squad-config", "account", "edit", "B", "--disable")
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        self.assertEqual(runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md").kind, "ok")
        self.assertEqual(self.rows(), [("engineer-b", "B"), ("engineer", "A")])
        self.assertIn("--resume", self.fake.harness_argvs()[-1])   # same model: the session goes on

    def test_fix_round_stays_on_its_profile(self):
        # Catches: a fix round moving to the first profile of the level while the task's own one can run.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.profile("engineer-b", "medium", account="B")
        runs.dispatch(self.sq, self.board, "OMI-2", "engineer-b", None, None)
        runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(self.rows(), [("engineer-b", "B"), ("engineer-b", "B")])

    def test_finish_carries_the_skills_used(self):
        # Catches: the skills a run used never reaching its agent_runs row.
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // x\n"},
                                                 skills=["omi-skills:execute", "omi-skills:debug"])
        runs.dispatch(self.sq, self.board, "OMI-2", None, None, None)
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual(rows[0]["skills"], {"omi-skills:execute": 1, "omi-skills:debug": 1})

    def test_run_row_exists_before_the_container(self):
        # Catches: the account looking idle (no running row) while its container starts, so a parallel pick reuses it.
        seen = []
        real = DockerContainers.ensure

        def ensure(*args, **kwargs):
            seen.append([r["outcome"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]])
            return real(*args, **kwargs)
        with mock.patch.object(DockerContainers, "ensure", ensure):
            runs.dispatch(self.sq, self.board, "OMI-2", None, None, None)
        self.assertEqual(seen[0], ["running"])

    def test_failed_container_start_closes_the_row(self):
        # Catches: a failed docker.ensure leaving the run row "running" for good.
        with mock.patch.object(DockerContainers, "ensure", side_effect=InfraError("docker run: boom")):
            with self.assertRaises(InfraError):
                runs.dispatch(self.sq, self.board, "OMI-2", None, None, None)
        self.assertEqual([r["outcome"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]], ["error"])


LIMITED = STREAM_LIMIT
EVENT = ('{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": {"five_hour": '
         '{"utilization": %s, "resetsAt": 4102444800, "status": "%s"}}}}')


class UsageLimit(unittest.TestCase):
    """A usage limit on one subscription moves the step to the next one, without counting an attempt."""
    setUp, tearDown, add_account = Runs.setUp, Runs.tearDown, Runs.add_account
    harness_env, dispatch = Runs.harness_env, Runs.dispatch

    def limited_on(self, *tokens, stdout=LIMITED, ok_event=EVENT % (0.3, "allowed")):
        """The harness hits the usage limit under these tokens; under any other it works, printing ok_event."""
        works = self.fake.agent

        def agent(slot, argv, cwd):
            if self.harness_env()["CLAUDE_CODE_OAUTH_TOKEN"] in tokens:
                return stdout
            return ok_event + "\n" + works(slot, argv, cwd)
        self.fake.agent = agent

    def spy(self):
        self.board.call = mock.Mock(wraps=self.board.call)
        return lambda *args: [c for c in self.board.call.call_args_list if c.args[:len(args)] == args]

    def usage(self, name):
        account = next(a for a in self.board.call("squad-config", "show")["accounts"] if a["name"] == name)
        return account["usage"]["five_hour"], account["resting_until"]

    def test_limit_text_fails_over_to_next_subscription(self):
        # Catches: a usage limit stopping the wave (or counting an attempt) while another subscription has quota.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A")
        calls = self.spy()
        with mock.patch.object(claudecode, "RESUME_ACROSS_ACCOUNTS", False):   # the rerun path
            self.assertEqual(self.dispatch().kind, "ok")
        rests = calls("squad-config", "account", "rest")
        self.assertEqual([c.args[3] for c in rests], ["A"])
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "usage_limit"), ("B", "ok")])
        self.assertEqual(rows[0]["slot"], rows[1]["slot"])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["engineer_session"], "s-1")
        self.assertEqual(self.usage("A")[0]["utilization"], 0.99)   # A's event forwarded
        self.assertEqual(self.usage("B")[0]["utilization"], 0.3)    # B's event forwarded
        self.assertIsNotNone(self.usage("A")[1])
        self.assertEqual([p.name for p in self.fake.runs("OMI-2").glob("run-*.json")], ["run-1.json"])
        self.assertEqual(len(self.fake.harness_argvs()), 2)
        self.assertEqual(self.fake.harness_argvs()[0], self.fake.harness_argvs()[1])   # rerun, not resume (resume off)

    def test_limited_event_rests_until_its_reset(self):
        # Catches: a rejected rate_limit_event ignored because the result text did not match.
        self.add_account("B", "tok-B", "--kind", "subscription")
        event = EVENT % (1.0, "rejected")
        self.limited_on("tok-A", stdout=event + '\n{"type": "result", "is_error": true, "session_id": "s-9", '
                                              '"result": "limit"}')
        calls = self.spy()
        self.assertEqual(self.dispatch().kind, "ok")
        self.assertEqual(calls("squad-config", "account", "rest"), [])   # the board rested A from the event
        self.assertEqual(self.usage("A")[1], "2100-01-01T00:00:00.000Z")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "usage_limit"), ("B", "ok")])

    def test_finished_run_with_limited_event_is_kept(self):
        # Catches: a run that finished its work thrown away because its quota ran out at the end.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("none", ok_event=EVENT % (1.0, "rejected"))
        self.assertEqual(self.dispatch().kind, "ok")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "ok")])
        self.assertEqual(self.usage("A")[1], "2100-01-01T00:00:00.000Z")

    def test_finished_run_survives_a_failed_usage_forward(self):
        # Catches: a finished run losing its run file and its push because the board refused the event lines.
        self.limited_on("none")
        self.board.usage = mock.Mock(side_effect=SquadError("omi-board: usage refused"))
        with mock.patch("sys.stderr") as err:
            self.assertEqual(self.dispatch().kind, "ok")
        self.board.usage.assert_called_once()
        self.assertTrue((self.fake.runs("OMI-2") / "run-1.json").exists())
        self.assertTrue((self.fake.runs("OMI-2") / "finish.json").exists())
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "ok")])
        self.assertIn("usage refused", "".join(c.args[0] for c in err.write.call_args_list))

    def test_every_subscription_limited_is_quota(self):
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A", "tok-B")
        outcome = self.dispatch()
        self.assertEqual(outcome.kind, "quota")
        self.assertTrue(outcome.detail.startswith("every subscription resting until "), outcome.detail)
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "usage_limit"), ("B", "usage_limit")])
        self.assertEqual(list(self.fake.runs("OMI-2").glob("run-*.json")), [])
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))

    def test_pinned_account_limited_is_quota_naming_it(self):
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("squad-config", "profile", "add", "engineer-a", "--role", "engineer", "--model", "sonnet",
                        "--effort", "medium", "--account", "A")
        self.sq = settings_file.load(self.sq.root)
        self.limited_on("tok-A")
        outcome = runs.dispatch(self.sq, self.board, "OMI-2", "engineer-a", None, None)
        self.assertEqual(outcome.kind, "quota")
        self.assertTrue(outcome.detail.startswith("A resting until "), outcome.detail)
        self.assertEqual([r["account"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]], ["A"])

    def test_resume_across_accounts(self):
        # With spike S2 confirmed, the next account resumes the limited session instead of starting over.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A")
        self.assertEqual(self.dispatch().kind, "ok")
        second = " ".join(self.fake.harness_argvs()[1])
        self.assertIn("--resume s-9", second)
        self.assertIn("/runs/OMI-2/usage-limit-1.md", second)

    def test_limit_moves_to_the_next_profile_of_the_level(self):
        # Catches: a limited pinned profile stopping quota while another profile of the level can run, or the
        # session resumed on a profile with another model (it must rerun from the pushed branch).
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        for name, model, account in (("low-b", "sonnet", "B"), ("low-a", "haiku", "A")):
            self.board.call("squad-config", "profile", "add", name, "--role", "engineer", "--model", model,
                            "--effort", "low", "--level", "low", "--account", account)
        self.board.call("edit", "OMI-2", "--level", "low")
        self.limited_on("tok-B")
        self.assertEqual(runs.dispatch(self.sq, self.board, "OMI-2", None, None, None).kind, "ok")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["profile"], r["account"], r["outcome"]) for r in rows],
                         [("low-b", "B", "usage_limit"), ("low-a", "A", "ok")])
        second = self.fake.harness_argvs()[1]
        self.assertNotIn("--resume", second)
        self.assertEqual(second[second.index("--model") + 1], "haiku")
        self.assertIn("/runs/OMI-2/task.md", " ".join(second))

    def harness_containers(self):
        return [slot for slot, argv in self.fake.calls if argv[0] == "claude"]

    def test_usage_limit_to_other_profile_gets_new_container(self):
        # Catches: another profile's run reusing the limited profile's container, losing the work volume, or a
        # container left running after the switch.
        self.add_account("B", "sk-b", "--kind", "api", "--protocol", "anthropic-messages",
                         "--base-url", "https://api.example.com/anthropic")
        self.board.call("squad-config", "account", "models", "B", "--add", "kimi-k2", "--fast", "kimi-k2")
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        for name, model, account in (("engineer-a", "sonnet", "A"), ("engineer-alt", "kimi-k2", "B")):
            self.board.call("squad-config", "profile", "add", name, "--role", "engineer", "--model", model,
                            "--effort", "medium", "--level", "low", "--account", account)
        self.board.call("edit", "OMI-2", "--level", "low")
        self.limited_on("tok-A")
        self.assertEqual(runs.dispatch(self.sq, self.board, "OMI-2", None, None, None).kind, "ok")
        first, second = (self.fake.cname("omi-2-ws-engineer-a-sonnet-medium"),
                         self.fake.cname("omi-2-ws-engineer-alt-kimi-k2-medium"))
        self.assertEqual(self.harness_containers(), [first, second])
        work = f"omi-{self.sq.label}-omi-2-work:/ws"
        self.assertEqual([c[c.index("--name") + 1] for c in self.fake.docker.named("run") if work in c],
                         [first, second])
        self.assertIn((second, ["git", "reset", "-q", "--hard"]), self.fake.calls)   # rerun in the new container
        self.assertEqual((self.fake.docker.running, self.fake.docker.stopped), (set(), {first, second}))
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)

    def test_usage_limit_same_profile_other_account_same_container(self):
        # Catches: a new container (and a lost workspace) for the same profile on another account.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A")
        outcome = runs.dispatch(self.sq, self.board, "OMI-2", "engineer", "claude-sonnet-5-5", None)
        self.assertEqual(outcome.kind, "ok")
        name = self.fake.cname("omi-2-ws-engineer-sonnet-5-5-medium")
        self.assertEqual(self.harness_containers(), [name, name])
        self.assertEqual(len(self.fake.docker.named("run")), 1)
        self.assertEqual(self.fake.docker.running, set())

    def test_reviewer_switch_prepares_the_new_container_before_resuming(self):
        # Catches: a reviewer resuming its limited session in another profile's container with an empty /ws
        # (reviewer containers share no work volume).
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("edit", "OMI-2", "--level", "medium")
        self.dispatch()
        self.board.call("squad-config", "profile", "remove", "reviewer-medium")
        for name, account in (("reviewer-a", "A"), ("reviewer-b", "B")):
            self.board.call("squad-config", "profile", "add", name, "--role", "reviewer", "--model", "sonnet",
                            "--effort", "medium", "--level", "medium", "--account", account)
        reviews = self.fake.reviewer
        self.fake.reviewer = lambda slot, argv, cwd: (
            LIMITED if self.harness_env()["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-A" else reviews(slot, argv, cwd))
        start = len(self.fake.calls)
        with mock.patch.object(claudecode, "RESUME_ACROSS_ACCOUNTS", True):
            outcome = runs.resume(self.sq, self.board, "OMI-2", "/runs/OMI-2/review-request.md", role="reviewer")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        second = self.fake.cname("omi-2-ws-reviewer-b-sonnet-medium")
        calls = [argv for slot, argv in self.fake.calls[start:] if slot == second]
        harness = [i for i, argv in enumerate(calls) if argv[0] == "claude"]
        prepare = [i for i, argv in enumerate(calls) if argv[1:3] == ["/opt/omi/jobs/slot_job.py", "prepare"]]
        self.assertEqual(len(harness), 1)
        self.assertIn("--resume", calls[harness[0]])   # the limited session goes on
        self.assertTrue(prepare and prepare[0] < harness[0], calls)

    def test_reset_time_is_local_and_ahead(self):
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))
        self.assertEqual(runs.reset_stamp("3:45pm", now), "2026-12-08T14:45:00Z")   # 15:45 local passed: tomorrow
        self.assertEqual(runs.reset_stamp("6pm", now), "2026-12-07T17:00:00Z")
        self.assertEqual(runs.reset_stamp("17:30", now), "2026-12-07T16:30:00Z")
        self.assertEqual(runs.reset_stamp("7pm (UTC)", now), "2026-12-07T19:00:00Z")
        self.assertEqual(runs.reset_stamp(None, now), "2026-12-07T16:00:00Z")      # none: +1 h
        self.assertEqual(runs.reset_stamp("soon", now), "2026-12-07T16:00:00Z")

    def test_reset_with_weekday_is_that_weekday(self):
        # Catches: a weekly limit ("resets Mon 12:00am") resting the account only until the next midnight.
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))   # Monday
        self.assertEqual(runs.reset_stamp("Thu 12:00am", now), "2026-12-09T23:00:00Z")   # Thursday 00:00 local
        self.assertEqual(runs.reset_stamp("Wed 9am (UTC)", now), "2026-12-09T09:00:00Z")
        self.assertEqual(runs.reset_stamp("Mon 12:00am", now), "2026-12-13T23:00:00Z")   # today's passed: next Monday
        self.assertEqual(runs.reset_stamp("Monday 6pm", now), "2026-12-07T17:00:00Z")    # today, still ahead

    def test_reset_zone_name_is_not_a_weekday(self):
        # Catches: "Monaco" or "Montreal" in the zone read as Monday, resting the account a week instead of a day.
        from datetime import datetime, timedelta, timezone
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo("America/Montreal")
        except ZoneInfoNotFoundError:
            self.skipTest("no zone data on this host (install tzdata); reset_stamp falls back to local time")
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone(timedelta(hours=1)))   # Monday
        self.assertEqual(runs.reset_stamp("3pm (Europe/Monaco)", now), "2026-12-08T14:00:00Z")   # passed: tomorrow
        self.assertEqual(runs.reset_stamp("Mon 12:00am (America/Montreal)", now), "2026-12-14T05:00:00Z")


if __name__ == "__main__":
    unittest.main()
