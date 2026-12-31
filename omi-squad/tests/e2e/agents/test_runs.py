"""The agent run, dispatch, resume and collect against the fake Docker: real git jobs, scripted agent, real board."""
import contextlib
import io
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from fake_squad import FakeSquad, add_account
from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.shared.adapters.sqlite.connection import open_readonly
from helpers import STREAM_LIMIT
from helpers import git, make_root
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases.agent_run import AGENT_RUN_SECONDS
from omi_squad.agents.use_cases.collect import collect
from omi_squad.agents.use_cases.dispatch import dispatch, last_run, resume
from omi_squad.agents.use_cases import dispatch as dispatch_use
from omi_squad.entry import wiring
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness
from omi_squad.pipeline.use_cases import merge
from omi_squad.shared.adapters.container_jobs import ContainerJobs
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain.errors import DockerTimeout, InfraError, SquadError
REAL_EXEC = DockerContainers.exec_   # captured before FakeSquad patches DockerContainers.exec_
REAL_RUN = docker_cli.run     # likewise: FakeSquad replaces cli.run per test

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
        return dispatch(wiring.agents_ports(self.sq, self.board), self.sq, key, "engineer", None, None)

    def test_dispatch_happy_path(self):
        outcome = self.dispatch()
        self.assertEqual(outcome, Outcome("ok", ""))
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["assignee"]), ("running", "engineer"))
        runs_list = self.board.call("agent-run", "list", "OMI-2")
        self.assertEqual(len(runs_list["runs"]), 1)
        self.assertEqual(runs_list["totals"]["cost_usd"], 0.055)
        state = RunState(self.sq).load("OMI-2")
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
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer", "claude-sonnet-5-5", None)
        name = self.fake.cname("omi-2-ws-engineer-sonnet-5-5-medium")
        self.assertEqual({slot for slot, argv in self.fake.calls if argv[0] == "claude"}, {name})
        self.assertEqual(self.fake.docker.named("stop"), [["docker", "stop", name]])
        self.assertEqual(self.fake.docker.running, set())
        self.assertEqual(self.board.call("agent-run", "list", "OMI-2")["runs"][0]["slot"], "engineer")
        self.assertEqual(self.board.show("OMI-2")["assignee"], "engineer")

    def test_overrides_model_and_effort(self):
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-deep", "haiku", "low")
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
        self.assertEqual(self.dispatch("OMI-2"), Outcome("ok", ""))
        self.assertTrue((self.fake.runs("OMI-2") / "context" / "design" / "users" / "list.html").exists())

    def test_dispatch_checks_design_once(self):
        # Catches: a UI dispatch running the design check (doc sync + doc show) twice.
        with mock.patch.object(dispatch_use.build_packet, "check_design") as check:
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
        self.assertEqual(collect(wiring.agents_ports(self.sq, self.board), "OMI-2").kind, "infra")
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
        self.assertIn("Invalid API key", collect(wiring.agents_ports(self.sq, self.board), "OMI-2").detail)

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
        outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        fresh = self.fake.harness_argvs()[-1]
        self.assertNotIn("--resume", fresh)
        self.assertIn("/runs/OMI-2/task.md", " ".join(fresh))
        self.assertIn("/runs/OMI-2/fix-1.md", " ".join(fresh))
        self.assertEqual(RunState(self.sq).load("OMI-2")["engineer_session"], "s-2")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["outcome"] for r in rows], ["ok", "error", "ok"])

    def test_resume_falls_back_only_once(self):
        self.dispatch()
        self.fake.agent = lambda slot, argv, cwd: ""
        self.harness_stderr("No conversation found with session ID: s-1")
        outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "infra")
        self.assertEqual(len(self.fake.harness_argvs()), 3)   # dispatch, resume, one fresh run

    def test_resume_without_session_starts_fresh(self):
        # Catches: `fix` after `clean --all` cleared the session stopping infra instead of starting over.
        self.dispatch()
        state = RunState(self.sq).load("OMI-2")
        state["engineer_session"] = None
        RunState(self.sq).save("OMI-2", state)
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"}, session="s-2")
        outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        self.assertNotIn("--resume", self.fake.harness_argvs()[-1])

    def test_missing_report_is_no_report_not_blocked(self):
        # Catches: collect moving the item to blocked before the pipeline gets its one nudge to write the report.
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n"}, status=None)
        outcome = self.dispatch()
        self.assertEqual(outcome, Outcome("no_report", "engineer wrote no valid report.md"))
        self.assertNotEqual(self.board.show("OMI-2")["status"], "blocked")

    ISSUE = ("# omi-squad: gate ignores verify paths\n\n## What happened\n\nThe gate ran no verify entry.\n\n"
             "## Expected\n\nIt runs them.\n\n## Framework\n\nomi-squad, `omi_squad.py run`\n\n"
             "## Reproduce\n\n1. Run a task.\n")

    def dispatch_reporting(self, issue):
        """An engineer run that writes `issue` to framework-issues.md, with a second board as the framework's."""
        framework = make_root(Path(self._tmp.name) / "framework")
        path = self.sq.root / ".omi" / "omi-setting.json"
        setting = json.loads(path.read_text(encoding="utf-8"))
        setting["field_feedback"] = {"workspace": framework.as_posix(), "redact": ["sandbox"]}
        path.write_text(json.dumps(setting), encoding="utf-8")
        self.sq = settings_file.load(self.sq.root)
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "y\n"}, also=lambda key, cwd: (self.fake.runs(key) / "framework-issues.md").write_text(
                issue, encoding="utf-8"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            outcome = self.dispatch()
        conn = open_readonly(framework)
        try:
            reports = SqliteReports(conn).list()
        finally:
            conn.close()
        return outcome, err.getvalue(), reports

    def test_framework_issue_reaches_the_framework_board(self):
        # Catches: an agent's framework issue lost, sent to the project's own board, or changing the outcome.
        outcome, err, reports = self.dispatch_reporting(self.ISSUE)
        self.assertEqual(outcome, Outcome("ok", ""))
        self.assertEqual(len(reports), 1, reports)
        self.assertEqual((reports[0]["key"], reports[0]["status"]), ("FB-1", "new"))
        self.assertIn("- ", reports[0]["body"])
        self.assertIn("omi-squad: OMI-2 reported to omi-framework: ", err)
        self.assertIn("FB-1 (new)", err)
        self.assertTrue((self.fake.runs("OMI-2") / "framework-issues-sent-1.md").exists())
        self.assertFalse((self.fake.runs("OMI-2") / "framework-issues.md").exists())
        self.assertEqual(self.board.call("list", "--label", "field-feedback"), [])

    def test_framework_issue_with_project_code_is_refused_and_kept(self):
        code = "```go\n" + "".join(f"line{i} := {i}\n" for i in range(10)) + "```\n"
        issue = self.ISSUE.replace("It runs them.\n", "It runs them.\n\n" + code)
        outcome, err, reports = self.dispatch_reporting(issue)
        self.assertEqual(outcome, Outcome("ok", ""))
        self.assertEqual(reports, [])
        self.assertIn("omi-squad: OMI-2 framework issue refused (too much project detail): "
                      "runs/OMI-2/framework-issues.md", err)
        self.assertEqual((self.fake.runs("OMI-2") / "framework-issues.md").read_text(encoding="utf-8"), issue)

    def test_needs_decision(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="which table?")
        outcome = self.dispatch()
        self.assertEqual(outcome, Outcome("needs_decision", "which table?"))
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")

    def test_skip_releases_finding(self):
        key = self.board.finding("add", "--repo", "sandbox/api", "--file", "a.go", "--line", "1",
                                 "--severity", "nit", "--text", "name")["keys"][0]
        self.fake.agent = self.fake.agent_writes({"a.go": "y\n"}, rulings=[f"Ruling: skip {key} too wide"])
        self.assertEqual(self.dispatch().kind, "ok")
        self.assertEqual(self.board.finding("show", key)["status"], "open")

    def test_skip_outside_releases_finding_marked(self):
        # Catches: an outside skip released without the marker (it would match the next task again),
        # or left planned instead of reopened.
        key = self.board.finding("add", "--repo", "sandbox/api", "--file", "a.go", "--line", "1",
                                 "--severity", "nit", "--text", "name")["keys"][0]
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "y\n"}, rulings=[f"Ruling: skip {key} outside Files: omi-squad/x.py"])
        self.assertEqual(self.dispatch().kind, "ok")
        finding = self.board.finding("show", key)
        self.assertEqual(finding["status"], "open")
        self.assertIn("outside Files: omi-squad/x.py", finding["text"])

    def test_resume_uses_session(self):
        self.dispatch()
        message = self.fake.runs("OMI-2") / "fix-1.md"
        message.write_text("rename x\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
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
        # picked profile's (or its model), in the resume argv or in the files written before the run. `engineer-deep` is high;
        # the recorded argv is the real adapter's.
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-deep", None, None)
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        seen = {}
        real_resume, real_files = claudecode.resume_cmd, claudecode.files_for

        def resume_cmd(session_id, message_file, role, model, effort, account=None):
            seen["resume"] = (model, effort)
            return real_resume(session_id, message_file, role, model, effort, account)

        def files_for(role, account, rules, model, *args):
            seen["files"] = args
            return real_files(role, account, rules, model, *args)

        with mock.patch.object(claudecode, "resume_cmd", resume_cmd), \
                mock.patch.object(claudecode, "files_for", files_for):
            outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        self.assertEqual(seen["resume"], ("opus", "high"))
        self.assertEqual(seen["files"], ("high",))
        argv = self.fake.harness_argvs()[-1]
        self.assertIn("--resume", argv)
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertEqual(argv[argv.index("--model") + 1], "opus")

    def test_report_is_fresh_each_run(self):
        # Catches: an old DONE report read again after a resume that wrote none.
        self.dispatch()
        self.fake.agent = self.fake.agent_writes({}, status=None)
        outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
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
        # in-progress/running, so finish never stops its containers or syncs the hubs.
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
        self.assertEqual(collect(wiring.agents_ports(self.sq, self.board), "OMI-2").kind, "ok")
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
        resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual([r["account"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]], ["A", "B"])
        self.assertEqual(self.harness_env(), {"CLAUDE_CODE_OAUTH_TOKEN": "tok-B"})

    def test_pinned_api_account(self):
        self.add_account("ds", "sk-ds", "--kind", "api", "--protocol", "anthropic-messages",
                         "--base-url", "https://api.deepseek.com/anthropic")
        self.board.call("squad-config", "account", "models", "ds", "--add", "deepseek-chat", "--fast", "deepseek-chat")
        self.board.call("squad-config", "profile", "add", "engineer-ds", "--role", "engineer", "--model",
                        "deepseek-chat", "--effort", "medium", "--account", "ds")
        self.sq = settings_file.load(self.sq.root)
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-ds", None, None)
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
        resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        collect(wiring.agents_ports(self.sq, self.board), "OMI-2")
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
        collect(wiring.agents_ports(self.sq, self.board), "OMI-2")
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
        self.assertEqual(last_run(wiring.agents_ports(self.sq, self.board), "OMI-2", "engineer")["harness"], "claudecode")
        other = self.other_harness()
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"}, session="o-1")
        outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        argv = self.fake.harness_argvs()[-1]
        self.assertIn("--other", argv)
        self.assertNotIn("--resume", argv)
        self.assertIn("/runs/OMI-2/fix-1.md", " ".join(argv))
        other.resume_cmd.assert_not_called()
        self.assertEqual(last_run(wiring.agents_ports(self.sq, self.board), "OMI-2", "engineer")["harness"], "other")

    def test_engineer_on_opencode(self):
        # Catches: an OpenCode pick run with Claude Code's argv, stdin, env or files.
        self.add_account("gw", "sk-gw", "--kind", "api", "--protocol", "openai-chat", "--base-url", "https://gw/v1")
        self.board.call("squad-config", "account", "models", "gw", "--add", "m1")
        self.board.call("squad-config", "profile", "add", "engineer-oc", "--role", "engineer", "--model", "m1",
                        "--effort", "medium", "--account", "gw", "--harness", "opencode")
        self.sq = settings_file.load(self.sq.root)
        written = []
        with mock.patch.object(DockerContainers, "write_file", lambda _c, name, path, text: written.append(path)):
            outcome = dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-oc", None, None)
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
            self.assertEqual(dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-x", None, None).kind, "ok")
            self.board.call("squad-config", "profile", "remove", "engineer-x")
            self.board.call("squad-config", "profile", "add", "engineer-x", "--role", "engineer", "--model", "m1",
                            "--effort", "medium", "--account", "gw", "--harness", "opencode")
            self.sq = settings_file.load(self.sq.root)
            self.assertEqual(dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-x", None, None).kind, "ok")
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
        collect(wiring.agents_ports(self.sq, self.board), "OMI-2")
        self.assertEqual(RunState(self.sq).load("OMI-2")["engineer_session"], "s-1")
        other = self.other_harness()
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"}, session="o-1")
        self.assertEqual(resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md").kind, "ok")
        self.assertNotIn("--resume", self.fake.harness_argvs()[-1])
        self.assertIn("--other", self.fake.harness_argvs()[-1])
        other.resume_cmd.assert_not_called()

    def test_session_harness_kept_with_the_session(self):
        # Catches: a later run on another harness that left no session (the stored one stays Claude Code's) making
        # the resume check and the transcript cleanup use that other harness.
        self.dispatch()
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["engineer_session"], state["engineer_session_harness"]), ("s-1", "claudecode"))
        with contextlib.ExitStack() as stack:
            self.other_harness(stack)
            self.fake.agent = lambda slot, argv, cwd: ""   # fails before any session exists
            self.assertEqual(resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md").kind, "infra")
        self.assertEqual(last_run(wiring.agents_ports(self.sq, self.board), "OMI-2", "engineer")["harness"], "other")
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["engineer_session"], state["engineer_session_harness"]), ("s-1", "claudecode"))
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        self.assertEqual(resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-2.md").kind, "ok")
        self.assertIn("--resume", self.fake.harness_argvs()[-1])   # the Claude Code session goes on
        with mock.patch.object(DockerContainers, "on_home") as on_home:
            merge._cleanup(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-2")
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
            collect(wiring.agents_ports(self.sq, self.board), "OMI-2")
        parse.assert_called()
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["outcome"], r["cost_usd"]) for r in rows], [("ok", 0.055)])
        self.assertEqual(RunState(self.sq).load("OMI-2")["engineer_session"], "s-1")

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
        with mock.patch.object(ContainerJobs, "prepare_slot", side_effect=InfraError("prepare failed")):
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
        self.assertEqual(AGENT_RUN_SECONDS, 60 * 60)
        with mock.patch.object(DockerContainers, "exec_", harness_exec), \
                mock.patch.object(docker_cli, "run", REAL_RUN), \
                mock.patch.object(docker_cli.subprocess, "run", subprocess_run):
            outcome = self.dispatch()
        self.assertEqual(seen, [AGENT_RUN_SECONDS])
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
                raise DockerTimeout("docker exec timed out after 3600 s",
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



if __name__ == "__main__":
    unittest.main()
