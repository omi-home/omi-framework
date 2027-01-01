"""Every subscription at its usage limit: stop `quota`, the item back to ready, nothing counted."""
from datetime import datetime
from unittest import mock

from fake_squad import PipelineBase, add_account
from helpers import STREAM_LIMIT, run_cli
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

    def _off_now(self):
        """Local hours off at any hour: <yesterday>-<tomorrow> 00:00-24:00."""
        return f"{self._days(-1)}-{self._days(1)} 00:00-24:00"

    def _not_off_now(self):
        """Local hours that never hold today: <today+3>-<today+4> 00:00-24:00."""
        return f"{self._days(3)}-{self._days(4)} 00:00-24:00"

    def test_only_low_engineer_in_off_hours_stops_quota_with_the_command(self):
        self.board.call("squad-config", "profile", "edit", "engineer-low",
                        "--off-hours", self._off_now())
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
                        "--off-hours", self._off_now())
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
                            "--off-hours", self._off_now())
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


if __name__ == "__main__":
    unittest.main()
