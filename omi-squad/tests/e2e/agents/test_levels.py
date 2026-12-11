"""The agent run, dispatch, resume and collect against the fake Docker: real git jobs, scripted agent, real board."""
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
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases.agent_run import AGENT_RUN_SECONDS
from omi_squad.agents.use_cases.collect import collect
from omi_squad.agents.use_cases.dispatch import dispatch, last_run, resume
from omi_squad.agents.use_cases import agent_run as agent_run_module
from omi_squad.agents.use_cases import dispatch as dispatch_use
from omi_squad.entry import wiring
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness
from omi_squad import pipeline
from omi_squad.shared.adapters.container_jobs import ContainerJobs
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain.errors import DockerTimeout, InfraError, SquadError
REAL_EXEC = DockerContainers.exec_   # captured before FakeSquad patches DockerContainers.exec_
REAL_RUN = docker_cli.run     # likewise: FakeSquad replaces cli.run per test

from e2e.agents.test_runs import Runs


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
        self.assertEqual(dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None).kind, "ok")
        self.assertEqual(self.model(self.fake.harness_argvs()[0]), "haiku")
        self.assertEqual(self.rows(), [("engineer-low", "A")])
        meta = json.loads((self.fake.runs("OMI-2") / "run-1.json").read_text(encoding="utf-8"))["meta"]
        self.assertEqual((meta["profile"], meta["level"]), ("engineer-low", "low"))

    def test_profile_option_overrides_the_level(self):
        # Catches: `run --profile P` ignored for a task whose level picks another profile.
        self.profile("engineer-low", "low", model="haiku")
        self.board.call("edit", "OMI-2", "--level", "low")
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-deep", None, None)
        self.assertEqual(self.model(self.fake.harness_argvs()[0]), "opus")
        self.assertEqual(self.rows(), [("engineer-deep", "A")])

    def test_no_profile_of_the_level_can_run_is_quota(self):
        # Catches: a task moved to another level's profile when its own level has none that can run.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.profile("engineer-low", "low", model="haiku", account="B")
        self.board.call("squad-config", "account", "edit", "B", "--disable")
        self.board.call("edit", "OMI-2", "--level", "low")
        outcome = dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None)
        self.assertEqual(outcome, Outcome("quota", "no engineer profile of level low can run; "
                                                        "engineer-low: account off"))
        self.assertEqual(self.rows(), [])

    def test_fix_round_repicks_in_the_level_when_its_profile_cannot_run(self):
        # Catches: a fix round stopping quota while another profile of the task's level can run.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.profile("engineer-b", "medium", account="B")
        self.board.call("squad-config", "profile", "move", "engineer-b", "1")
        self.board.call("edit", "OMI-2", "--level", "medium")
        self.assertEqual(dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None).kind, "ok")
        self.board.call("squad-config", "account", "edit", "B", "--disable")
        self.fake.agent = self.fake.agent_writes({"b.go": "package a\n"})
        self.assertEqual(resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md").kind, "ok")
        self.assertEqual(self.rows(), [("engineer-b", "B"), ("engineer", "A")])
        self.assertIn("--resume", self.fake.harness_argvs()[-1])   # same model: the session goes on

    def test_fix_round_stays_on_its_profile(self):
        # Catches: a fix round moving to the first profile of the level while the task's own one can run.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.profile("engineer-b", "medium", account="B")
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-b", None, None)
        resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(self.rows(), [("engineer-b", "B"), ("engineer-b", "B")])

    def test_finish_carries_the_skills_used(self):
        # Catches: the skills a run used never reaching its agent_runs row.
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // x\n"},
                                                 skills=["omi-skills:execute", "omi-skills:debug"])
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None)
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
            dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None)
        self.assertEqual(seen[0], ["running"])

    def test_failed_container_start_closes_the_row(self):
        # Catches: a failed docker.ensure leaving the run row "running" for good.
        with mock.patch.object(DockerContainers, "ensure", side_effect=InfraError("docker run: boom")):
            with self.assertRaises(InfraError):
                dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None)
        self.assertEqual([r["outcome"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]], ["error"])



if __name__ == "__main__":
    unittest.main()
