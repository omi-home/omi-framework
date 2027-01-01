"""agent_run with fake ports: a usage-limited first pick fails over to the second; one slot, rows closed."""
import json
import subprocess
import unittest
from pathlib import PurePosixPath
from unittest import mock

import helpers  # noqa: F401
from fake_ports import (FakeBoard, FakeContainers, FakeFiles, FakeHarnesses, FakeJobs, FakeSlotLock, FakeState,
                        FakeTemplates, fake_ports)
from omi_squad.agents.use_cases import agent_run as agent_run_use
from omi_squad.agents.use_cases.agent_run import agent_run
from omi_squad.agents.use_cases.collect import collect
from omi_squad.shared.adapters.harness import opencode
from omi_squad.shared.domain.errors import DockerTimeout, InfraError
from omi_squad.shared.domain.squad import Squad


class _Adapter:
    NAME = "fake"
    RESUME_ACROSS_ACCOUNTS = False

    def __init__(self, results):
        self.results = list(results)

    def build_cmd(self, *a):
        return ["fresh"]

    def resume_cmd(self, *a):
        return ["resume"]

    def can_resume(self, account):
        return True

    def session_gone(self, stdout, stderr):
        return False

    def provider_unavailable(self, stdout, stderr):
        return "No active credentials" in f"{stdout}{stderr}"

    def start_locked(self, stdout, stderr):
        return "database is locked" in (stderr or "").lower()

    def files_for(self, role, account, rules, model, effort):
        return {"/home/AGENTS.md": rules}

    def env_for(self, account, secret, role):
        return {}

    def parse_result(self, stdout, model=None):
        return self.results.pop(0)


def _parsed(ok=True, session="s-1", usage_text=None):
    return {"session_id": session, "ok": ok, "input_tokens": 1, "output_tokens": 2, "cache_read_tokens": 0,
            "cache_creation_tokens": 0, "cost_usd": 0.01, "duration_ms": 5, "model": "m",
            "error": None if ok else "limited", "rate_limit_events": [], "usage_limit_text": usage_text,
            "skills": {}}


class AgentRunFakes(unittest.TestCase):
    def setUp(self):
        self.sq = Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")
        self.files = FakeFiles(runs={"OMI-2": {"report.md": "Status: DONE\n"}})

    def test_usage_limit_first_pick_second_runs_row_left_for_collect(self):
        picks = [
            {"profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "A"},
            {"profile": "eng-b", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "B"},
        ]
        board = FakeBoard(picks=picks)
        adapter = _Adapter([_parsed(ok=False, session="s-9", usage_text={"resets": "5pm"}), _parsed(ok=True)])
        containers = FakeContainers(results=[
            subprocess.CompletedProcess([], 0, "limited-out", ""),
            subprocess.CompletedProcess([], 0, "", ""),   # git reset on the rerun
            subprocess.CompletedProcess([], 0, "", ""),   # git clean on the rerun
            subprocess.CompletedProcess([], 0, "ok-out", ""),
        ])
        slot_lock = FakeSlotLock()
        ports = fake_ports(board=board, containers=containers, jobs=FakeJobs(), state=FakeState(),
                           harnesses=FakeHarnesses({"fake": adapter}), slot_lock=slot_lock, files=self.files)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertIsNone(outcome)   # the second pick ran to completion
        self.assertEqual(slot_lock.holders, {})   # slot released
        self.assertIn(("call", ("squad-config", "account", "rest", "A", "--until", "2026-12-07T17:00:00Z", "--error", "usage limit: resets 5pm"), None), board.calls)   # A rested
        self.assertEqual([r["outcome"] for r in board.run_rows], ["usage_limit", "running"])
        runs = self.files.runs["OMI-2"]
        self.assertEqual(sorted(runs), ["limited-1.json", "lint.json", "run-1.json", "task.md"])   # the old report is gone
        limited = json.loads(runs["limited-1.json"])
        self.assertEqual(limited["stdout"], "limited-out")
        stored = json.loads(runs["run-1.json"])
        self.assertEqual(stored["stdout"], "ok-out")
        self.assertEqual(stored["meta"]["account"], "B")

    def _credential_ports(self, picks, results, outputs):
        board = FakeBoard(picks=picks)
        containers = FakeContainers(results=[subprocess.CompletedProcess([], 0, out, "") for out in outputs])
        ports = fake_ports(board=board, containers=containers, jobs=FakeJobs(), state=FakeState(),
                           harnesses=FakeHarnesses({"fake": _Adapter(results)}), files=self.files)
        return board, ports

    def _credential_failure(self):
        return {**_parsed(ok=False), "error": "opencode run did not finish: No active credentials for provider: x"}

    def test_provider_unavailable_moves_to_next_profile(self):
        # Catches: a gateway credential error on one profile failing the run instead of trying the next profile of
        # the level, or resting an account whose other models still work (OMI-425).
        picks = [
            {"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "A"},
            {"profile": "p2", "level": "medium", "harness": "fake", "model": "m2", "effort": "low", "account": "A"},
        ]
        board, ports = self._credential_ports(picks, [self._credential_failure(), _parsed(ok=True)],
                                              ["No active credentials for provider: x", "", "", "ok-out"])
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertIsNone(outcome)
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows], [("p1", "error"), ("p2", "running")])
        self.assertIn(("pick_for", "engineer", "medium", ("p1",)), board.calls)
        self.assertFalse([c for c in board.calls if c[0] == "call" and "rest" in c[1]])
        skipped = json.loads(self.files.runs["OMI-2"]["run-1.json"])   # the skipped run's output is kept
        self.assertEqual((skipped["meta"]["profile"], skipped["stdout"]), ("p1", "No active credentials for provider: x"))
        self.assertEqual(json.loads(self.files.runs["OMI-2"]["run-2.json"])["stdout"], "ok-out")

    def test_provider_unavailable_with_no_profile_left_is_infra(self):
        # Catches: the last profile's credential error reported as a quota wait instead of an infra stop.
        picks = [{"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        board, ports = self._credential_ports(picks, [self._credential_failure()],
                                              ["No active credentials for provider: x"])
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual(outcome.kind, "infra")
        self.assertTrue(outcome.detail.startswith("opencode run did not finish: No active credentials"))
        self.assertTrue(outcome.detail.endswith("; no other engineer profile of level medium can run"))
        self.assertEqual([r["outcome"] for r in board.run_rows], ["error"])

    def test_provider_unavailable_with_a_resting_profile_left_is_quota(self):
        # Catches: a credential skip stopping the task as infra while another profile of the level only rests and
        # will run once it is back.
        picks = [{"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        board, ports = self._credential_ports(picks, [self._credential_failure()],
                                              ["No active credentials for provider: x"])
        resting = "quota: no engineer profile of level medium can run; p1: skipped in this step; p2: resting until 5pm"
        self._then_quota(board, resting)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual((outcome.kind, outcome.detail), ("quota", resting.removeprefix("quota:").strip()))

    def test_provider_unavailable_with_an_off_hours_profile_left_is_quota(self):
        # Catches: a credential skip stopping the task as infra while another profile of the level is in its off
        # hours and comes back by itself, and the stop not saying how to run it now anyway.
        picks = [{"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        board, ports = self._credential_ports(picks, [self._credential_failure()],
                                              ["No active credentials for provider: x"])
        off = "quota: no engineer profile of level medium can run; p1: skipped in this step; p2: off hours until 11:00"
        self._then_quota(board, off)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual((outcome.kind, outcome.detail),
                         ("quota", off.removeprefix("quota:").strip() +
                          "; run it now anyway: run OMI-2 --profile p2"))

    @staticmethod
    def _then_quota(board, text):
        """The fake board's `pick_for` hands out the scripted picks, then raises `text`."""
        def pick_for(role, level, exclude=()):
            board.calls.append(("pick_for", role, level, tuple(exclude)))
            if board.picks:
                return board._next(role)
            from omi_squad.shared.domain.errors import SquadError
            raise SquadError(text)
        board.pick_for = pick_for

    def test_provider_unavailable_with_an_unpinned_profile_resting_is_quota(self):
        # Catches: the step parked as infra when the profile left is unpinned and its usage limit earlier in this
        # step rested every subscription: it runs again once one is back.
        picks = [
            {"profile": "p2", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "A"},
            {"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "B"},
        ]
        board, ports = self._credential_ports(
            picks, [_parsed(ok=False, usage_text={"resets": "5pm"}), self._credential_failure()],
            ["limited-out", "", "", "No active credentials for provider: x"])
        resting = ("quota: no engineer profile of level medium can run; p1: skipped in this step"
                   "; p2: resting until 2026-12-07T17:00:00.000Z")
        self._then_quota(board, resting)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual((outcome.kind, outcome.detail), ("quota", resting.removeprefix("quota:").strip()))
        self.assertEqual([r["outcome"] for r in board.run_rows], ["usage_limit", "error"])

    def test_forced_profile_provider_unavailable_is_not_retried(self):
        # Catches: `run --profile P` trying another profile after P's credential error.
        picks = [{"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        board, ports = self._credential_ports(picks, [self._credential_failure()],
                                              ["No active credentials for provider: x"])
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False, profile="p1",
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertIsNone(outcome)   # as today: collect reads the failed run
        self.assertEqual([c for c in board.calls if c[0] in ("pick", "pick_for")], [("pick", "p1")])
        self.assertEqual([r["outcome"] for r in board.run_rows], ["running"])
        self.assertIn("run-1.json", self.files.runs["OMI-2"])

    DOWN = json.dumps({"type": "error", "sessionID": "ses_1", "error": {
        "name": "APIError", "data": {"message": "upstream failed", "statusCode": 503}}}) + "\n"
    WORKS = json.dumps({"type": "step_finish", "sessionID": "ses_2", "part": {"reason": "stop"}}) + "\n"

    GO_ACCOUNTS = {"Go": "https://opencode.ai/inference/go/openai/v1"}
    GO_LIMIT = json.dumps({"type": "error", "sessionID": "ses_1", "error": {"name": "GoUsageLimit", "data": {
        "message": "Weekly usage limit reached", "statusCode": 429, "resetsAt": "2026-12-12T08:00:00.000Z"}}}) + "\n"

    def _run_opencode(self, picks, outputs, role="engineer", **kwargs):
        """A run on the real OpenCode adapter; `picks` are (profile, model, account), `outputs` the harness stdouts;
        an account in `GO_ACCOUNTS` has the base URL of a Go plan.
        Returns the outcome, the board, the harness argvs and every command of the containers."""
        board = FakeBoard(picks=[{"profile": p, "level": "medium", "harness": "opencode", "model": m, "effort": "low",
                                  "account": a, "protocol": "openai-chat",
                                  "base_url": self.GO_ACCOUNTS.get(a, "https://gw.example/v1")}
                                 for p, m, a in picks])
        self.containers = containers = FakeContainers()
        commands, outputs = [], list(outputs)

        def exec_(name, argv, **kw):
            commands.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, outputs.pop(0) if argv[0] == "opencode" else "", "")
        containers.exec_ = exec_
        self.jobs = FakeJobs()
        real_job = self.jobs.job
        self.jobs.job = lambda name, job, *a: commands.append([job, *a]) or real_job(name, job, *a)
        ports = fake_ports(board=board, containers=containers, jobs=self.jobs, files=self.files)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng" if role == "engineer" else "rev", role=role,
                            finish=kwargs.pop("finish", False),
                            fresh=lambda h, m, e: h.build_cmd("/runs/OMI-2/task.md", role, m, e), **kwargs)
        self.assertEqual(outputs, [])
        return outcome, board, [c for c in commands if c[0] == "opencode"], commands

    def test_same_model_and_account_is_not_tried_again(self):
        # Catches: a second profile on the model that is down run for nothing, or its account rested (OMI-601).
        outcome, board, _, _ = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "A"), ("p3", "m2", "A")], [self.DOWN, self.WORKS])
        self.assertIsNone(outcome)
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows], [("p1", "error"), ("p3", "running")])
        self.assertEqual([c[3:] for c in board.calls if c[0] == "pick_for"], [(), (("p1",),), (("p1", "p2"),)])
        self.assertFalse([c for c in board.calls if c[0] == "call" and "rest" in c[1]])

    def test_model_override_counts_as_the_model_that_is_down(self):
        # Catches: `run --model M` with M down tried again on each profile of the account, by the profile's own model.
        outcome, board, _, _ = self._run_opencode([("p1", "m1", "A"), ("p2", "m2", "A")], [self.DOWN], model="m9")
        self.assertEqual(outcome.kind, "infra")
        self.assertEqual([r["profile"] for r in board.run_rows], ["p1"])

    def test_other_account_with_the_same_model_is_tried(self):
        # Catches: the model given up on every account because one gateway has it down.
        outcome, board, _, _ = self._run_opencode([("p1", "m1", "A"), ("p2", "m1", "B")], [self.DOWN, self.WORKS])
        self.assertIsNone(outcome)
        self.assertEqual([(r["account"], r["outcome"]) for r in board.run_rows], [("A", "error"), ("B", "running")])

    def test_session_is_resumed_by_the_next_profile(self):
        # Catches: the work of a run cut off by its gateway dropped although the next profile can go on with it.
        outcome, _, runs, commands = self._run_opencode([("p1", "m1", "A"), ("p2", "m1", "B")], [self.DOWN, self.WORKS])
        self.assertIsNone(outcome)
        self.assertEqual(runs[1][:6], ["opencode", "run", "--format", "json", "--session", "ses_1"])
        self.assertIn("Read /runs/OMI-2/model-down-1.md and act on it.", runs[1][-1])
        self.assertIn("Continue the task where you left off", self.files.runs["OMI-2"]["model-down-1.md"])
        self.assertEqual(len(self.jobs.prepared_calls), 1)   # the same workspace, as it is
        self.assertNotIn("git", [c[0] for c in commands])

    def test_go_limit_rests_the_account_and_the_next_profile_resumes(self):
        # Catches: a weekly Go limit that stops the task, or rests the account for an hour; a session resumed under
        # the provider it was made with, which the next account's config does not have.
        outcome, board, runs, _ = self._run_opencode([("p1", "m1", "Go"), ("p2", "m1", "B")],
                                                     [self.GO_LIMIT, self.WORKS])
        self.assertIsNone(outcome)
        rests = [c[1] for c in board.calls if c[0] == "call" and "rest" in c[1]]
        self.assertEqual([r[3:6] for r in rests], [("Go", "--until", "2026-12-12T08:00:00Z")])
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows],
                         [("p1", "usage_limit"), ("p2", "running")])
        self.assertEqual(runs[1][4:8], ["--session", "ses_1", "-m", "omi/m1"])
        self.assertIn("Read /runs/OMI-2/usage-limit-1.md and act on it.", runs[1][-1])

    def test_session_of_an_api_key_goes_on_under_go(self):
        # Catches: the picked account not reaching the resume, which then names the provider `omi`.
        outcome, _, runs, _ = self._run_opencode([("p1", "m1", "A"), ("p2", "m1", "Go")], [self.DOWN, self.WORKS])
        self.assertIsNone(outcome)
        self.assertEqual(runs[1][4:8], ["--session", "ses_1", "-m", "opencode-go/m1"])

    def test_other_model_restarts_from_the_pushed_branch(self):
        # Catches: a session resumed on a model it did not run on, or a rerun on the earlier run's leftovers.
        outcome, _, runs, commands = self._run_opencode([("p1", "m1", "A"), ("p2", "m2", "A")], [self.DOWN, self.WORKS])
        self.assertIsNone(outcome)
        self.assertNotIn("--session", runs[1])
        configs = [text for _, path, text in self.containers.written if path.endswith("/opencode.json")]
        self.assertEqual(json.loads(configs[-1])["model"], "omi/m2")
        self.assertIn(["git", "reset", "-q", "--hard"], commands)
        self.assertEqual(len(self.jobs.kept_calls), 2)

    def test_model_down_pushes_the_work_before_the_next_profile(self):
        # Catches: the uncommitted work of a run cut off by its gateway dropped by the rerun's reset, or linted.
        outcome, _, _, commands = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m2", "A")], [self.DOWN, self.WORKS], finish=True)
        self.assertIsNone(outcome)
        steps = [" ".join(c[:2]) for c in commands]
        self.assertLess(steps.index("slot_job finish"), steps.index("git reset"))
        self.assertEqual(steps[:steps.index("git reset")].count("gate_job lint"), 0)

    def test_model_down_with_no_profile_left_pushes_the_work(self):
        # Catches: the work of the last profile's run left in the slot when the step stops.
        outcome, _, _, commands = self._run_opencode([("p1", "m1", "A")], [self.DOWN], finish=True)
        self.assertEqual(outcome.kind, "infra")
        self.assertEqual([" ".join(c[:2]) for c in commands if c[0].endswith("_job")], ["slot_job finish"])

    def test_usage_limit_pushes_the_work_before_the_next_profile(self):
        # Catches: the uncommitted work of a run cut off at its limit dropped by the rerun's reset (OMI-627), or linted.
        outcome, _, _, commands = self._run_opencode(
            [("p1", "m1", "Go"), ("p2", "m2", "B")], [self.GO_LIMIT, self.WORKS], finish=True)
        self.assertIsNone(outcome)
        steps = [" ".join(c[:2]) for c in commands]
        self.assertLess(steps.index("slot_job finish"), steps.index("git reset"))
        self.assertEqual(steps[:steps.index("git reset")].count("gate_job lint"), 0)

    def test_usage_limit_with_no_profile_left_pushes_the_work(self):
        # Catches: the work of the last profile's run left in the slot when the step stops at a limit.
        outcome, _, _, commands = self._run_opencode([("p1", "m1", "Go")], [self.GO_LIMIT], finish=True)
        self.assertEqual(outcome.kind, "quota")
        self.assertEqual([" ".join(c[:2]) for c in commands if c[0].endswith("_job")], ["slot_job finish"])

    def test_usage_limit_of_a_reviewer_pushes_nothing(self):
        # Catches: a reviewer's scratch files committed to the task branch when its run hits a limit.
        outcome, board, _, commands = self._run_opencode(
            [("p1", "m1", "Go"), ("p2", "m2", "B")], [self.GO_LIMIT, self.WORKS], role="reviewer")
        self.assertIsNone(outcome)
        self.assertEqual([r["outcome"] for r in board.run_rows], ["usage_limit", "running"])
        self.assertNotIn("slot_job finish", [" ".join(c[:2]) for c in commands])

    def test_forced_profile_still_stops(self):
        # Catches: `run --profile P` moved to another profile when P's model is down.
        outcome, board, _, _ = self._run_opencode([("p1", "m1", "A"), ("p2", "m2", "B")], [self.DOWN], profile="p1")
        self.assertIsNone(outcome)   # collect reads the failed run
        self.assertEqual([r["profile"] for r in board.run_rows], ["p1"])
        failed = opencode.parse_result(json.loads(self.files.runs["OMI-2"]["run-1.json"])["stdout"])
        self.assertEqual((failed["ok"], failed["error"]), (False, "HTTP 503: upstream failed"))

    def test_stop_names_the_model_and_the_code(self):
        # Catches: a stop that leaves the user to search which model is down.
        outcome, _, _, _ = self._run_opencode([("p1", "m1", "A"), ("p2", "m1", "A")], [self.DOWN])
        self.assertEqual((outcome.kind, outcome.detail),
                         ("infra", "HTTP 503 from m1: upstream failed; no other engineer profile of level medium can run"))

    SILENT = json.dumps({"type": "step_start", "sessionID": "ses_1", "part": {"type": "step-start"}}) + "\n"
    SILENT_NO_SESSION = json.dumps({"type": "step_start", "part": {"type": "step-start"}}) + "\n"

    def test_first_silent_run_resumes_its_session_on_the_same_pick(self):
        # Catches: a run whose stream went silent stopping the task, resting its account or losing its work (OMI-740).
        outcome, board, runs, commands = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "B")], [self.SILENT, self.WORKS], finish=True)
        self.assertIsNone(outcome)
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows], [("p1", "error"), ("p1", "running")])
        self.assertEqual(len([c for c in board.calls if c[0] == "pick_for"]), 1)
        self.assertFalse([c for c in board.calls if c[0] == "call" and "rest" in c[1]])
        self.assertEqual(runs[1][4:6], ["--session", "ses_1"])
        self.assertIn("Read /runs/OMI-2/silent-1.md and act on it.", runs[1][-1])
        kept = self.files.runs["OMI-2"]
        self.assertIn("stopped because the model's stream went silent. Continue", kept["silent-1.md"])
        self.assertEqual(json.loads(kept["run-1.json"])["stdout"], self.SILENT)
        steps = [" ".join(c[:2]) for c in commands]
        resumed = [i for i, c in enumerate(commands) if c[0] == "opencode"][1]
        self.assertIn("slot_job finish", steps[:resumed])
        self.assertNotIn("gate_job lint", steps[:resumed])
        self.assertNotIn("git reset", steps)   # the same workspace, as it is
        self.assertEqual(len(self.jobs.prepared_calls), 1)

    def test_second_silent_run_moves_to_the_next_profile(self):
        # Catches: a model that hangs every time resumed for ever, or its model tried again by another profile.
        outcome, board, runs, _ = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "A"), ("p3", "m1", "B")], [self.SILENT, self.SILENT, self.WORKS])
        self.assertIsNone(outcome)
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows],
                         [("p1", "error"), ("p1", "error"), ("p3", "running")])
        self.assertFalse([c for c in board.calls if c[0] == "call" and "rest" in c[1]])
        self.assertEqual(runs[2][4:6], ["--session", "ses_1"])
        self.assertIn("Read /runs/OMI-2/silent-2.md and act on it.", runs[2][-1])
        self.assertIn("the model's stream went silent", self.files.runs["OMI-2"]["silent-2.md"])

    def test_silent_run_of_the_next_profile_is_not_resumed(self):
        # Catches: the one resume counted per profile instead of per step.
        outcome, board, _, _ = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "B")], [self.SILENT] * 3)
        self.assertEqual(outcome.kind, "infra")
        self.assertEqual([r["profile"] for r in board.run_rows], ["p1", "p1", "p2"])

    def test_second_silent_run_with_no_profile_left_is_infra(self):
        outcome, board, _, commands = self._run_opencode([("p1", "m1", "A")], [self.SILENT] * 2, finish=True)
        self.assertEqual((outcome.kind, outcome.detail),
                         ("infra", "opencode run did not finish: the model's stream went silent in an unfinished step; "
                                   "no other engineer profile of level medium can run"))
        self.assertEqual([r["outcome"] for r in board.run_rows], ["error", "error"])
        self.assertEqual([" ".join(c[:2]) for c in commands if c[0].endswith("_job")], ["slot_job finish"] * 2)

    def test_silent_run_without_a_session_moves_to_the_next_profile(self):
        # Catches: a resume with no session to resume.
        outcome, board, runs, _ = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "B")], [self.SILENT_NO_SESSION, self.WORKS])
        self.assertIsNone(outcome)
        self.assertEqual([r["profile"] for r in board.run_rows], ["p1", "p2"])
        self.assertNotIn("--session", runs[1])

    def test_forced_profile_silent_twice_is_a_plain_failure(self):
        # Catches: `run --profile P` moved to another profile, or resumed more than once.
        outcome, board, runs, _ = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "B")], [self.SILENT] * 2, profile="p1")
        self.assertIsNone(outcome)   # collect reads the failed run
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows], [("p1", "error"), ("p1", "running")])
        self.assertEqual(runs[1][4:6], ["--session", "ses_1"])
        self.assertIn("run-2.json", self.files.runs["OMI-2"])

    def test_forced_profile_silent_without_a_session_is_a_plain_failure(self):
        outcome, board, _, _ = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "B")], [self.SILENT_NO_SESSION], profile="p1")
        self.assertIsNone(outcome)
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows], [("p1", "running")])

    def test_silent_run_of_a_reviewer_resumes_and_pushes_nothing(self):
        # Catches: a reviewer's scratch files committed to the task branch, or its silent run not resumed.
        outcome, board, runs, commands = self._run_opencode(
            [("p1", "m1", "A")], [self.SILENT, self.WORKS], role="reviewer")
        self.assertIsNone(outcome)
        self.assertEqual([r["outcome"] for r in board.run_rows], ["error", "running"])
        self.assertEqual(runs[1][4:6], ["--session", "ses_1"])
        self.assertNotIn("slot_job finish", [" ".join(c[:2]) for c in commands])

    def test_stream_timeout_event_list_resumes_then_moves_to_the_next_profile(self):
        # Catches: OpenCode's SSE read timeout ending a run as a plain failure (OMI-783).
        events = [
            {"type": "step_start", "sessionID": "ses_1", "timestamp": 1767225600000, "part": {"type": "step-start"}},
            {"type": "tool_use", "sessionID": "ses_1", "timestamp": 1767225601000, "part": {"tool": "bash"}},
            {"type": "step_finish", "sessionID": "ses_1", "timestamp": 1767225602000, "part": {"reason": "tool-calls"}},
        ]
        events += [{"type": "step_start", "sessionID": "ses_1", "timestamp": 1767225900000 + i * 300000,
                    "part": {"type": "step-start"}} for i in range(6)]
        events.append({"type": "error", "sessionID": "ses_1", "timestamp": 1767227401000, "error": {
            "name": "APIError", "data": {"message": "SSE read timed out", "isRetryable": True,
                                         "metadata": {"code": "ProviderResponseStreamError"}}}})
        stdout = "".join(json.dumps(e) + "\n" for e in events)
        parsed = opencode.parse_result(stdout)
        self.assertEqual((parsed["ok"], parsed["silent"], parsed["session_id"]), (False, True, "ses_1"))
        self.assertEqual(parsed["error"], "opencode run did not finish: the model's stream went silent in an "
                                          "unfinished step, last event at 00:30:00 UTC")
        outcome, board, runs, _ = self._run_opencode(
            [("p1", "m1", "A"), ("p2", "m1", "A"), ("p3", "m1", "B")], [stdout, stdout, self.WORKS])
        self.assertIsNone(outcome)
        self.assertEqual([(r["profile"], r["outcome"]) for r in board.run_rows],
                         [("p1", "error"), ("p1", "error"), ("p3", "running")])
        self.assertEqual(runs[1][4:6], ["--session", "ses_1"])
        self.assertEqual(runs[2][4:6], ["--session", "ses_1"])
        self.assertIn("Read /runs/OMI-2/silent-1.md and act on it.", runs[1][-1])
        self.assertIn("Read /runs/OMI-2/silent-2.md and act on it.", runs[2][-1])
        self.assertFalse([c for c in board.calls if c[0] == "call" and "rest" in c[1]])

    def _locked_ports(self, picks, results, outputs):
        board = FakeBoard(picks=picks)
        containers = FakeContainers(results=[subprocess.CompletedProcess([], 0, out, err)
                                             for out, err in outputs])
        ports = fake_ports(board=board, containers=containers, jobs=FakeJobs(), state=FakeState(),
                           harnesses=FakeHarnesses({"fake": _Adapter(results)}), files=self.files)
        return board, ports

    def _locked_failure(self):
        return {**_parsed(ok=False, session=None), "error": "opencode run did not finish: "}

    def test_start_locked_retries_the_same_pick(self):
        # Catches: a locked-database start failing the run as infra instead of retrying the same pick
        # once it passes (OMI-531).
        picks = [{"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        board, ports = self._locked_ports(picks, [self._locked_failure(), _parsed(ok=True)],
                                          [("", "Error: Unexpected error database is locked"), ("", ""),
                                           ("", ""), ("ok-out", "")])
        with mock.patch.object(agent_run_use, "START_RETRY_SECONDS", (0, 0, 0)):
            outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                                fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertIsNone(outcome)
        self.assertEqual([r["profile"] for r in board.run_rows], ["p1", "p1"])
        self.assertEqual([r["outcome"] for r in board.run_rows], ["error", "running"])
        self.assertIn("run-1.json", self.files.runs["OMI-2"])
        self.assertEqual(json.loads(self.files.runs["OMI-2"]["run-1.json"])["stdout"], "ok-out")
        self.assertEqual(len([c for c in board.calls if c[0] == "pick_for"]), 1)   # the same pick, not a new one

    def test_start_locked_resumes_the_same_session(self):
        # Catches: a locked-database retry of a resumed session running fresh instead of resuming it again.
        picks = [{"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        board, ports = self._locked_ports(picks, [self._locked_failure(), _parsed(ok=True)],
                                          [("", "Error: Unexpected error database is locked"), ("", ""), ("ok-out", "")])
        argv_seen = []
        orig_exec = ports.containers.exec_
        def exec_(name, argv, **kw):
            argv_seen.append(list(argv))
            return orig_exec(name, argv, **kw)
        ports.containers.exec_ = exec_
        with mock.patch.object(agent_run_use, "START_RETRY_SECONDS", (0, 0, 0)):
            outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                                fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e),
                                session={"id": "ses-9", "message": "/runs/OMI-2/fix-1.md",
                                         "model": "m", "harness": "fake"})
        self.assertIsNone(outcome)
        self.assertEqual([a for a in argv_seen if a in (["fresh"], ["resume"])], [["resume"], ["resume"]])
        self.assertEqual([r["outcome"] for r in board.run_rows], ["error", "running"])

    def test_start_locked_four_times_stops_after_three_retries(self):
        # Catches: a locked-database start retrying without the three-retry limit, or picking another profile.
        picks = [
            {"profile": "p1", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "A"},
            {"profile": "p2", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "B"},
        ]
        board, ports = self._locked_ports(
            picks, [self._locked_failure() for _ in range(4)],
            [("", "Error: Unexpected error database is locked"), ("", ""), ("", "")] * 3 +
            [("", "Error: Unexpected error database is locked")])
        with mock.patch.object(agent_run_use, "START_RETRY_SECONDS", (0, 0, 0)):
            outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                                fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertIsNone(outcome)   # as today: collect reads the failed run
        self.assertEqual([r["profile"] for r in board.run_rows], ["p1"] * 4)
        self.assertEqual([r["outcome"] for r in board.run_rows], ["error"] * 3 + ["running"])
        self.assertIn("run-1.json", self.files.runs["OMI-2"])
        self.assertEqual(len([c for c in board.calls if c[0] == "pick_for"]), 1)   # no other profile picked

    def _run_role(self, role, kind, jobs=None, finish=None, on_exec=lambda: None):
        picks = [{"profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        jobs = jobs or FakeJobs()
        self.containers = FakeContainers()
        real = self.containers.exec_
        self.containers.exec_ = lambda *a, **kw: on_exec() or real(*a, **kw)
        ports = fake_ports(board=FakeBoard(picks=picks), containers=self.containers, jobs=jobs,
                           harnesses=FakeHarnesses({"fake": _Adapter([_parsed()])}), files=self.files)
        outcome = agent_run(ports, self.sq, "OMI-2", kind=kind, role=role,
                            finish=role == "engineer" if finish is None else finish,
                            fresh=lambda h, m, e: h.build_cmd("", role, m, e))
        self.assertIsNone(outcome)
        return jobs

    def test_engineer_run_prepares_with_keep_work(self):
        # Catches: an engineer rerun's prepare dropping commits a stopped run never pushed.
        jobs = self._run_role("engineer", "eng")
        self.assertEqual(len(jobs.prepared_calls), 1)
        self.assertEqual(jobs.kept_calls, jobs.prepared_calls)

    def test_reviewer_run_prepares_without_keep_work(self):
        # Catches: a reviewer slot's local changes being rescued onto the task branch.
        jobs = self._run_role("reviewer", "rev")
        self.assertEqual(len(jobs.prepared_calls), 1)
        self.assertEqual(jobs.kept_calls, [])

    def test_role_rules_packet_and_finish_go_through_the_ports(self):
        # Catches: the role's AGENTS.md or the packet's report section read from somewhere else, finish.json lost.
        templates = FakeTemplates({("engineer", "AGENTS.md"): "engineer rules",
                                   ("", "report.md"): "Write `{report}`."})
        picks = [{"profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        self.containers = FakeContainers(results=[subprocess.CompletedProcess([], 0, "out", "")])
        jobs = FakeJobs(job_results=[{"files": ["a.go"], "ok": True}])
        ports = fake_ports(board=FakeBoard(picks=picks), containers=self.containers, jobs=jobs,
                           harnesses=FakeHarnesses({"fake": _Adapter([_parsed()])}), files=self.files,
                           templates=templates)
        self.assertIsNone(agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                                    fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e)))
        self.assertEqual([w[2] for w in self.containers.written], ["engineer rules"])
        self.assertIn("## Report\n\nWrite `/runs/OMI-2/report.md`.\n", self.files.runs["OMI-2"]["task.md"])
        self.assertEqual(json.loads(self.files.runs["OMI-2"]["finish.json"]), {"files": ["a.go"], "ok": True})

    LINT = ("gate_job", ("lint", "--root", "/ws", "--task", "/runs/OMI-2/lint.json"))

    def test_engineer_lint_runs_after_push_in_the_same_container(self):
        # Catches: omi-lint judging the branch before the leftovers are committed, in a stopped or another
        # container, or its answer not kept for the pipeline.
        jobs = FakeJobs(job_results=[{"files": []}, {"ok": False, "change": ["v"]}])
        stopped = []
        real = jobs.job
        jobs.job = lambda name, *a: stopped.append(list(self.containers.stopped)) or real(name, *a)
        self._run_role("engineer", "eng", jobs)
        self.assertEqual([f"{job}:{args[0]}" for _, job, args in jobs.job_calls], ["slot_job:finish", "gate_job:lint"])
        self.assertEqual(jobs.job_calls[1][1:], self.LINT)
        self.assertEqual(jobs.job_calls[0][0], jobs.job_calls[1][0])
        self.assertEqual(stopped, [[], []])
        self.assertEqual(json.loads(self.files.read("OMI-2", "lint-result.json")), {"ok": False, "change": ["v"]})

    def test_old_result_is_removed_before_the_run(self):
        # Catches: the result of an earlier run returned to the engineer as if it were new.
        self.files.write("OMI-2", "lint-result.json", "old")
        seen = []
        self._run_role("engineer", "eng",
                       on_exec=lambda: seen.append(self.files.exists("OMI-2", "lint-result.json")))
        self.assertEqual(seen, [False])

    def test_reviewer_run_is_not_linted(self):
        # Catches: a reviewer's run linted, or dropping the engineer's result.
        self.files.write("OMI-2", "lint-result.json", "engineer's")
        jobs = self._run_role("reviewer", "rev", finish=True)
        self.assertNotIn("gate_job", [call[1] for call in jobs.job_calls])
        self.assertEqual(self.files.read("OMI-2", "lint-result.json"), "engineer's")

    def test_failed_lint_job_keeps_the_run(self):
        # Catches: a broken omi-lint losing a finished and pushed run, or leaving a result nobody can read.
        jobs = FakeJobs()
        real = jobs.job

        def job(name, job_name, *args):
            if job_name == "gate_job":
                raise InfraError("omi-lint: broken")
            return real(name, job_name, *args)
        jobs.job = job
        self._run_role("engineer", "eng", jobs)   # asserts the run ended as finished
        self.assertIn("run-1.json", self.files.runs["OMI-2"])
        self.assertIsNone(self.files.read("OMI-2", "lint-result.json"))

    def test_hung_run_with_a_report_is_linted(self):
        # Catches: a run that finished and only hung reaching the gate with its violations unreturned.
        jobs = FakeJobs()
        ports = self._timed_out_ports(jobs, writes_report=True)
        self.assertIsNone(agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                                    fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e)))
        self.assertEqual([call[1:] for call in jobs.job_calls][1:], [self.LINT])
        self.assertTrue(self.files.exists("OMI-2", "lint-result.json"))

    def test_stalled_run_keeps_its_output_in_a_numbered_log(self):
        # Catches: a second stall overwriting the first one's output, or the message naming the wrong file.
        self.files.runs["OMI-2"]["stalled-1.log"] = "first"
        adapter = _Adapter([])
        picks = [{"profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        containers = FakeContainers()

        def exec_(name, argv, **kw):
            if argv == ["fresh"]:
                raise DockerTimeout("timed out", stdout="half ", stderr="way")
            return subprocess.CompletedProcess(argv, 0, "", "")
        containers.exec_ = exec_
        ports = fake_ports(board=FakeBoard(picks=picks), containers=containers,
                           harnesses=FakeHarnesses({"fake": adapter}), files=self.files)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual(outcome.kind, "stalled")
        self.assertIn("see /runs/OMI-2/stalled-2.log", outcome.detail)
        self.assertEqual(self.files.runs["OMI-2"]["stalled-2.log"], "half way")

    def _timed_out_ports(self, jobs, finish=True, writes_report=False, results=()):
        picks = [{"profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        containers = FakeContainers()
        containers.seen = []   # (what happened, what) in order: exec_/stop calls vs. the finish job

        orig_job = jobs.job

        def job(name, *a):
            containers.seen.append(("job", name, a))
            return orig_job(name, *a)
        jobs.job = job
        orig_exec = containers.exec_

        def exec_(name, argv, **kw):
            containers.seen.append(("exec", name, list(argv)))
            if argv == ["fresh"]:
                if writes_report:
                    self.files.runs["OMI-2"]["report.md"] = "Status: DONE\n"
                raise DockerTimeout("timed out", stdout="half ", stderr="way")
            return orig_exec(name, argv, **kw)
        containers.exec_ = exec_
        orig_stop = containers.stop

        def stop(name):
            containers.seen.append(("stop", name, None))
            return orig_stop(name)
        containers.stop = stop
        orig_ensure = containers.ensure

        def ensure(*a, **kw):
            containers.seen.append(("ensure", a, kw))
            return orig_ensure(*a, **kw)
        containers.ensure = ensure
        return fake_ports(board=FakeBoard(picks=picks), containers=containers, jobs=jobs,
                          harnesses=FakeHarnesses({"fake": _Adapter(results)}), files=self.files)

    def _running_json_during(self, end):
        """agent_run whose harness call ends by `end()`; returns running.json as the harness saw it."""
        picks = [{"profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "A"}]
        containers, seen = FakeContainers(), []

        def exec_(name, argv, **kw):
            if argv == ["fresh"]:
                seen.append(self.files.read("OMI-2", "running.json"))
                return end()
            return subprocess.CompletedProcess(argv, 0, "", "")
        containers.exec_ = exec_
        ports = fake_ports(board=FakeBoard(picks=picks), containers=containers,
                           harnesses=FakeHarnesses({"fake": _Adapter([_parsed()])}), files=self.files)
        try:
            agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                      fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        except InfraError:
            pass
        return json.loads(seen[0])

    def test_running_json_lives_only_while_the_harness_runs(self):
        # Catches: a run this process saw end being recorded a second time by a later rescue, or a killed one
        # leaving no trace of its run row.
        def timeout():
            raise DockerTimeout("timed out", stdout="", stderr="")

        def error():
            raise InfraError("docker down")
        for end in (lambda: subprocess.CompletedProcess([], 0, "out", ""), timeout, error):
            with self.subTest(end=end.__name__):
                self.assertEqual(self._running_json_during(end), {
                    "profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                    "account": "A", "run_id": 1, "slot": "engineer", "role": "engineer"})
                self.assertFalse(self.files.exists("OMI-2", "running.json"))

    def test_timeout_with_commit_and_no_report_pushes_and_stalls(self):
        # Catches: a stalled run's commits staying in the slot, lost to collect/gate (OMI-359).
        jobs = FakeJobs()
        ports = self._timed_out_ports(jobs)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual(outcome.kind, "stalled")
        self.assertEqual(len(jobs.job_calls), 1)
        name, job_name, args = jobs.job_calls[0]
        self.assertEqual(job_name, "slot_job")
        self.assertEqual(args, ("finish", "--repo", "/ws/sandbox/api", "--branch", "task/OMI-2",
                                "--message", "chore: leftovers of OMI-2", "--base", "develop"))

    def test_timeout_after_report_counts_as_finished(self):
        # Catches: a finished-but-hung run stopping `stalled` (or collecting `infra` for having no JSON
        # result) though it wrote its report.
        jobs = FakeJobs()
        # collect re-parses the hung run's stdout: no JSON result line (the usual hang).
        ports = self._timed_out_ports(jobs, writes_report=True, results=[_parsed(ok=False, session=None)])
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertIsNone(outcome)
        self.assertEqual([args[0] for _, _, args in jobs.job_calls], ["finish", "lint"])
        self.assertEqual(collect(ports, "OMI-2").kind, "ok")

    def test_timeout_stops_harness_before_push(self):
        # Catches: the stall push committing files of an agent still running (hung harness writes after
        # the finish job copied the tree).
        jobs = FakeJobs()
        ports = self._timed_out_ports(jobs)
        containers = ports.containers
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual(outcome.kind, "stalled")
        finish_at = next(i for i, c in enumerate(containers.seen) if c[0] == "job" and "finish" in c[2])
        # Catches: the re-ensure removed, so the stall push runs on a stopped container.
        stopped_at = [i for i, c in enumerate(containers.seen) if c[0] == "stop"]
        self.assertTrue(stopped_at, containers.seen)
        ensured_at = [i for i, c in enumerate(containers.seen) if c[0] == "ensure"]
        self.assertTrue(ensured_at, containers.seen)
        self.assertLess(stopped_at[0], ensured_at[-1])
        self.assertLess(ensured_at[-1], finish_at)

    def test_timeout_reensure_failure_skips_push_and_names_it(self):
        # Catches: a failed re-ensure swallowed, so push() runs on a stopped container and its docker
        # exec error masks the real start failure in the stall detail.
        jobs = FakeJobs()
        ports = self._timed_out_ports(jobs)
        orig_ensure = ports.containers.ensure
        calls = []

        def ensure(*a, **kw):
            calls.append(a)
            if len(calls) > 1:   # the re-ensure after the stall stop
                raise InfraError("container failed to start")
            return orig_ensure(*a, **kw)
        ports.containers.ensure = ensure
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual(outcome.kind, "stalled")
        self.assertIn("push failed: container failed to start", outcome.detail)
        self.assertFalse(jobs.job_calls)

    def test_timeout_with_invalid_report_still_stalled(self):
        # Catches: a hung run with an invalid report.md counting as finished (push happened, old stall text lost).
        jobs = FakeJobs()
        ports = self._timed_out_ports(jobs, writes_report=False, results=[])
        orig = ports.containers.exec_

        def exec_(name, argv, **kw):
            if argv == ["fresh"]:
                ports.files.runs["OMI-2"]["report.md"] = "half-written, no status line\n"
            return orig(name, argv, **kw)
        ports.containers.exec_ = exec_
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual(outcome.kind, "stalled")
        self.assertIn("passed 60 min with no result", outcome.detail)

    def test_reviewer_timeout_still_stalled(self):
        # Catches: a hung reviewer/QC run counting as finished (only an engineer run can).
        jobs = FakeJobs()
        ports = self._timed_out_ports(jobs)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="rev", role="reviewer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "reviewer", m, e))
        self.assertEqual(outcome.kind, "stalled")

    def test_time_limit_is_per_role(self):
        # Catches: the quality control agent cut off at the engineer's hour, or its stop naming the wrong limit.
        self.assertEqual(agent_run_use.RUN_SECONDS["quality-control-engineer"], 120 * 60)
        for role, minutes in (("quality-control-engineer", 120), ("reviewer", 60), ("engineer", 60)):
            with self.subTest(role=role):
                seen = []
                picks = [{"profile": "p", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                          "account": "A"}]
                containers = FakeContainers()

                def exec_(name, argv, timeout=None, **kw):
                    if argv == ["fresh"]:
                        seen.append(timeout)
                        raise DockerTimeout("timed out", stdout="", stderr="")
                    return subprocess.CompletedProcess(argv, 0, "", "")
                containers.exec_ = exec_
                ports = fake_ports(board=FakeBoard(picks=picks), containers=containers,
                                   harnesses=FakeHarnesses({"fake": _Adapter([])}), files=self.files)
                outcome = agent_run(ports, self.sq, "OMI-2", kind="rev", role=role, finish=False,
                                    fresh=lambda h, m, e: h.build_cmd("", role, m, e))
                self.assertEqual(seen, [minutes * 60])
                self.assertIn(f"{role} run passed {minutes} min with no result", outcome.detail)

    def test_timeout_push_failure_stays_stalled_with_push_failed(self):
        # Catches: a failed push on stall surfacing as infra instead of a stalled outcome.
        class FailingJobs(FakeJobs):
            def job(self, name, job_name, *args):
                self.job_calls.append((name, job_name, args))
                raise InfraError("slot_job finish in slot: hook declined")
        jobs = FailingJobs()
        ports = self._timed_out_ports(jobs)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=True,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertEqual(outcome.kind, "stalled")
        self.assertIn("push failed", outcome.detail)


if __name__ == "__main__":
    unittest.main()
