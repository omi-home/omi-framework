"""Every subscription at its usage limit: stop `quota`, the item back to ready, nothing counted."""
from datetime import datetime
from unittest import mock

from fake_squad import PipelineBase, add_account, off_now
from helpers import STREAM_LIMIT, git, run_cli
from omi_squad.pipeline.domain.stops import needs_main
from omi_squad.pipeline.use_cases import run_task
from omi_squad.pipeline.use_cases.run import run
from omi_squad.agents.use_cases import dispatch as agents_dispatch_mod
from omi_squad.agents.use_cases.dispatch import resume as agents_resume
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.adapters.docker.containers import DockerContainers


class Quota(PipelineBase):
    """Every subscription at its usage limit: stop `quota`, the item back to ready, nothing counted."""

    def setUp(self):
        super().setUp()
        add_account(self.sq.root, "B", "tok-B", "--kind", "subscription")
        limited = STREAM_LIMIT
        fake_exec, self.limited = DockerContainers.exec_, set()

        def exec_(_c, slot, argv, *, env=None, **kwargs):
            if argv[0] == "claude" and env and env["CLAUDE_CODE_OAUTH_TOKEN"] in self.limited:
                return mock.Mock(stdout=limited)
            return fake_exec(_c, slot, argv, **kwargs)
        self._exec = mock.patch.object(DockerContainers, "exec_", exec_)
        self._exec.start()

    def tearDown(self):
        self._exec.stop()
        super().tearDown()

    def test_every_subscription_limited_stops_quota(self):
        self.limited = {"tok-A", "tok-B"}
        self.board.call("edit", "OMI-2", "--level", "medium")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "quota")])
        self.assertRegex(stops[0].detail,   # the rest ends at the limit's reset time, which follows today's date
                         r"^no engineer profile of level medium can run; engineer: resting until \S+Z$")
        self.assertTrue(needs_main(stops[0]))
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(self.board.call("locks"), [])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)

    def test_cli_line_names_the_reset(self):
        self.limited = {"tok-A", "tok-B"}
        self.board.call("edit", "OMI-2", "--level", "medium")
        code, out, _ = run_cli(self.sq.root, "run", "OMI-2")
        self.assertEqual(code, 10)
        self.assertRegex(out, r"(?m)^OMI-2 quota: no engineer profile of level medium can run; engineer: \S")

    def test_quota_in_a_fix_round_is_not_counted(self):
        # Catches: a usage limit spending one of max_attempts.
        self.fake.verify_plan.write_text("1")   # the gate fails once: the fix round hits the limit
        real = agents_resume

        def resume(*args, **kwargs):
            self.limited = {"tok-A", "tok-B"}
            return real(*args, **kwargs)
        with mock.patch.object(agents_dispatch_mod, "resume", resume):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "quota")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(self.board.call("locks"), [])

    @staticmethod
    def _days(offset):
        days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
        return days[(datetime.now().weekday() + offset) % 7]

    def _not_off_now(self):
        """Local hours that never hold today: <today+3>-<today+4> 00:00-24:00."""
        return f"{self._days(3)}-{self._days(4)} 00:00-24:00"

    def test_only_low_engineer_in_off_hours_stops_quota_with_the_command(self):
        self.board.call("squad-config", "profile", "edit", "engineer-low",
                        "--off-hours", off_now())
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "quota")])
        self.assertRegex(stops[0].detail,
                         r"^no engineer profile of level low can run; engineer-low: off hours until [^;]+; "
                         r"run it now anyway: run OMI-2 --profile engineer-low$")
        self.assertTrue(needs_main(stops[0]))
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(self.board.call("locks"), [])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)

    def test_the_named_command_runs_a_profile_inside_its_off_hours(self):
        self.board.call("squad-config", "profile", "edit", "engineer-low",
                        "--off-hours", off_now())
        code, out, err = run_cli(self.sq.root, "run", "OMI-2", "--profile", "engineer-low")
        self.assertEqual(code, 0, f"{out}\n{err}")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer-low"])
        self.assertEqual(self.board.show("OMI-2")["status"], "done")

    def test_a_fix_round_keeps_its_profile_when_its_off_hours_begin(self):
        # Catches: a gate failure moving the fix round to another profile (losing the session) once the profile
        # that ran the first round enters its off hours.
        self.board.call("squad-config", "profile", "edit", "engineer-low",
                        "--off-hours", self._not_off_now())
        self.fake.verify_plan.write_text("1")   # the first gate fails; the fix round passes
        real_gate = run_task.gate

        def gate(*args, **kwargs):
            self.board.call("squad-config", "profile", "edit", "engineer-low",
                            "--off-hours", off_now())
            return real_gate(*args, **kwargs)

        with mock.patch.object(run_task, "gate", gate):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual([s.kind for s in stops], ["merged"])
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer-low", "engineer-low"])
        argvs = self.fake.harness_argvs()
        self.assertEqual(len(argvs), 2)
        self.assertIn("--resume", argvs[1])
        self.assertEqual(argvs[1][argvs[1].index("--resume") + 1], "s-1")

    def _limit(self, *_):
        self.limited = {"tok-A", "tok-B"}

    def _lift(self):
        self.limited = set()
        for name in ("A", "B"):
            self.board.call("squad-config", "account", "rest", name, "--until", "none", "--error", "")

    def _freed(self):
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"], self.board.call("locks")), ("ready", "todo", []))

    def _quota_at_review(self):
        """OMI-2 passed its gate, then every reviewer was limited; the limit is lifted again."""
        self.board.call("edit", "OMI-2", "--risk", "medium")
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"}, also=self._limit)
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "quota")])
        self._freed()
        self._lift()

    def test_run_after_a_limited_review_goes_on_at_the_gate(self):
        # Catches: the next `run` dispatching a reviewed-only task again, so its finished work is thrown away.
        self._quota_at_review()
        commit = git(self.fake.hub(), "rev-parse", "task/OMI-2")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")], stops)
        self.assertEqual(len(self.fake.harness_argvs()), 1)
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)
        self.assertIn(commit, git(self.fake.hub(), "rev-list", "develop").split())

    def test_run_after_a_quota_at_the_review_of_a_task_without_a_done_report_merges_it(self):
        # Catches: the run after the limit dispatching a reviewed task again because its report is not
        # DONE (its engineer asked a question), so a second engineer run throws the work away.
        self.board.call("edit", "OMI-2", "--risk", "medium")
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"},
                                                 status="NEEDS_DECISION", question="may I also touch shared.go?")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "needs_decision")])
        self.board.call("edit", "OMI-2", "--file", "modify:shared.go")   # main answered: Files corrected
        self.limited = {"tok-A", "tok-B"}   # the gate passes, every reviewer is limited
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 10, err)
        self.assertIn("OMI-2 quota:", out)
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["last_stop"], state["stage_before_wait"]), ("quota", "review"))
        self._freed()
        self._lift()
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // thrown away\n"})
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")], stops)
        self.assertEqual(len(self.fake.harness_argvs()), 1)   # one engineer run in all
        self.assertIn("NEEDS_DECISION",
                      (self.fake.runs("OMI-2") / "report.md").read_text(encoding="utf-8"))

    def test_run_after_a_limited_fix_round_gives_the_same_file_again(self):
        # Catches: the fix message lost, the branch reset, or an older `stage_before_wait` (`review`, of the findings
        # stop) sending the unfixed work to the gate.
        self.board.call("edit", "OMI-2", "--risk", "medium")
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: risk: unchecked error", "No findings.")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "findings")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["stage_before_wait"], "review")
        commit = git(self.fake.hub(), "rev-parse", "task/OMI-2")
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self._limit()
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "quota")])
        self._freed()
        self._lift()
        seen = []
        self.fake.agent = self.fake.agent_writes(
            {"shared.go": "package a // fixed\n"},
            also=lambda _key, cwd: seen.append(git(cwd, "rev-list", "HEAD").split()))
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")], stops)
        argvs = self.fake.harness_argvs()
        self.assertEqual(len(argvs), 2)
        self.assertIn("/runs/OMI-2/fix-1.md", " ".join(argvs[1]))
        self.assertIn(commit, seen[0])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)   # the round that ran, once

    def test_run_while_another_item_holds_the_lock_is_refused_and_goes_on_later(self):
        # Catches: the refused run parking the item or forgetting the quota stop, so the next one starts over.
        self._quota_at_review()
        self.board.call("lock", "OMI-3")   # shares shared.go
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual([(s.kind, s.detail) for s in stops],
                         [("refused", "omi-board: locked: shared.go (OMI-3)")])
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(RunState(self.sq).load("OMI-2")["last_stop"], "quota")
        self.board.call("unlock", "OMI-3")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")], stops)
        self.assertEqual(len(self.fake.harness_argvs()), 1)


if __name__ == "__main__":
    unittest.main()
