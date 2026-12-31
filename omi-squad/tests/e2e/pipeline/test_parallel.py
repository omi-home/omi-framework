"""Two tasks in one run, and the CLI's stop lines and exit codes."""
from unittest import mock

import pytest

from fake_squad import PipelineBase
from helpers import HUB_LOG, git, run_cli
from omi_squad.pipeline.use_cases import merge
from omi_squad.pipeline.use_cases.run import run
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker import images as docker_images
from omi_squad.shared.domain.errors import InfraError


@pytest.mark.real_board
class Parallel(PipelineBase):
    plan = "plan-independent.md"

    def setUp(self):
        super().setUp()
        self.fake.push_to_develop({"b.go": "package a\n"})
        git(self.fake.host, "pull", "-q", "--ff-only", str(self.fake.hub()), "develop")

    def test_two_tasks_merge_serially(self):
        # Review Focus 2: both merge, one at a time, develop only fast-forwards.
        self.fake.agent = self.fake.agent_writes(
            lambda key: {"a.go": "package a // 2\n"} if key == "OMI-2" else {"b.go": "package a // 3\n"},
            session=lambda key: f"s-{key}")
        stops = run(self.ports(), self.sq, ["OMI-2", "OMI-3"])
        self.assertEqual(sorted(self.kinds(stops)), [("OMI-2", "merged"), ("OMI-3", "merged")])
        log = git(self.fake.hub(), *HUB_LOG)
        self.assertIn("feat: OMI-2", log)
        self.assertIn("feat: OMI-3", log)
        self.assertEqual(git(self.fake.hub(), "log", "--merges", "--oneline", "develop"), "")
        self.assertEqual(self.fake.stop_alls, [1])

    def _early_stop_agent(self, first_stopped):
        """OMI-2 stops (blocked) at once; OMI-3 only ends after OMI-2's stop line came out."""
        blocked = self.fake.agent_writes({}, status="BLOCKED", question="no db")
        done = self.fake.agent_writes({"b.go": "x\n"})
        seen = []

        def agent(slot, argv, cwd):
            if "OMI-2" in " ".join(argv):
                return blocked(slot, argv, cwd)
            seen.append(first_stopped.wait(10))
            return done(slot, argv, cwd)
        return agent, seen

    def test_on_stop_fires_when_the_task_stops(self):
        # Catches: stop lines only printed once every pipeline of the wave has ended.
        import threading
        first = threading.Event()
        self.fake.agent, seen = self._early_stop_agent(first)
        got = []
        stops = run(self.ports(), self.sq, ["OMI-2", "OMI-3"],
                             on_stop=lambda s: (got.append(s.key), first.set()))
        self.assertEqual(seen, [True])
        self.assertEqual(got[0], "OMI-2")
        self.assertEqual(sorted(got), ["OMI-2", "OMI-3"])
        self.assertEqual(len(stops), 2)

    def test_cli_prints_each_stop_line_once_as_it_happens(self):
        import threading
        from omi_squad.entry.cli import output
        first = threading.Event()
        self.fake.agent, seen = self._early_stop_agent(first)
        printed = []
        real = output._print_stop

        def spy(stop):
            printed.append(stop.key)
            real(stop)
            first.set()
        with mock.patch.object(output, "_print_stop", spy):
            code, out, err = run_cli(self.sq.root, "run", "OMI-2", "OMI-3")
        self.assertEqual(seen, [True], err)
        self.assertEqual(printed[0], "OMI-2")
        lines = out.strip().splitlines()
        self.assertEqual(sum("OMI-2 blocked: no db" in l for l in lines), 1, out)
        self.assertEqual(sum(l.startswith("OMI-3 ") for l in lines), 1, out)
        self.assertEqual(len(lines), 2, out)
        self.assertEqual(code, 10)

    def test_cli_exit_codes(self):
        code, out, err = run_cli(self.sq.root, "run", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.fake.agent = self.fake.agent_writes({"b.go": "x\n"}, status="BLOCKED", question="no db")
        code, out, err = run_cli(self.sq.root, "run", "--wave")
        self.assertEqual((code, out.strip()), (10, "OMI-3 blocked: no db"), err)
        with mock.patch.object(docker_images, "ensure_image", side_effect=InfraError(docker_cli.DAEMON_DOWN)):
            code, out, err = run_cli(self.sq.root, "run", "OMI-3")
        self.assertEqual((code, err.strip()), (3, docker_cli.DAEMON_DOWN))

    def test_cli_fix_copies_message(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="q")
        run_cli(self.sq.root, "run", "OMI-2")
        answer = self.sq.root / "answer.md"
        answer.write_text("do it\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "z\n"})
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", str(answer))
        self.assertEqual(code, 0, err + out)
        self.assertTrue((self.fake.runs("OMI-2") / "report.md").exists())
        self.assertIn("/runs/OMI-2/fix-1.md", " ".join(self.fake.harness_argvs()[-1]))

    def test_cli_merge_brings_slots_up_first(self):
        # Catches: `merge` failing after a run stopped the slots (OMI-17).
        seen = []
        with mock.patch.object(merge, "drain_queue", lambda p, sq, **kw: seen.append(len(self.fake.ups)) or []):
            code, out, err = run_cli(self.sq.root, "merge")
        self.assertEqual((code, seen), (0, [1]), err)
        # Catches: `merge` leaving the slots running when no task is active any more.
        self.assertEqual(self.fake.stop_alls, [1])


if __name__ == "__main__":
    unittest.main()
