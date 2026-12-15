"""Docker volumes: group removal and clean (keep waiting tasks' volumes)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, FakeDocker, make_root, run_cli
from omi_squad.agents.use_cases.dispatch import dispatch
from omi_squad.entry import wiring
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker import volumes as volumes_mod
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness

SKILLS = PLUGIN.parent / "omi-skills"
_real_stop_all = DockerContainers.stop_all   # the real one: FakeSquad wraps it
LAYER = "RUN echo other-harness-layer"


def other_harness(case):
    """Register a second adapter "other" with its own image layer for the test."""
    other = mock.Mock(wraps=claudecode, NAME="other", HOME="/home/node/.other", IMAGE_LAYER=LAYER)
    other.pack_skills = mock.Mock()
    case.enterContext(mock.patch.dict(harness.ADAPTERS, {"other": other}))
    return other


class Volumes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {
            "apps": [{"path": "sandbox/api", "stack": "go"}]}})
        self.sq = settings_file.load(self.root)
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _clean(self, all_, keep_tasks):
        h = self.sq.label
        fake = FakeDocker({("docker", "ps"): (0, "omi-104-ws-gate\nomi-105-ws-gate\n"),
                           ("docker", "volume", "ls"): (0, f"omi-{h}-eng-home\nomi-{h}-rev-home\n"
                                                           f"omi-{h}-omi-104-work\nomi-{h}-omi-105-work\n"),
                           ("docker", "image", "ls"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            removed = volumes_mod.clean(self.sq, all_, keep_tasks)
        return fake, removed

    def test_remove_group_only_that_task(self):
        fake = FakeDocker({("docker", "ps"): (0, "omi-104-ws-gate\nomi-104-ws-engineer-x\n")})
        with mock.patch.object(docker_cli, "run", fake):
            volumes_mod.remove_group(self.sq, "OMI-104")
        ps = fake.named("ps")[0]
        self.assertIn("-a", ps)
        self.assertIn(f"label=omi.squad={self.sq.label}", ps)
        self.assertIn("label=omi.task=OMI-104", ps)
        self.assertEqual(fake.named("rm"), [["docker", "rm", "-f", "omi-104-ws-gate", "omi-104-ws-engineer-x"]])
        self.assertEqual(fake.named("volume rm"), [["docker", "volume", "rm", f"omi-{self.sq.label}-omi-104-work"]])

    def test_remove_group_without_containers(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "volume", "rm"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake):
            volumes_mod.remove_group(self.sq, "OMI-104")   # no work volume: not an error
        self.assertEqual(fake.named("rm"), [])

    def test_clean_keeps_every_harness_home(self):
        other_harness(self)
        h = self.sq.label
        fake = FakeDocker({("docker", "ps"): (0, ""),
                           ("docker", "volume", "ls"): (0, f"omi-{h}-eng-home\nomi-{h}-other-rev-home\n"
                                                           f"omi-{h}-omi-105-work\n")})
        with mock.patch.object(docker_cli, "run", fake):
            volumes_mod.clean(self.sq, False, {"OMI-104"})
        self.assertEqual(fake.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-omi-105-work"]])

    def test_clean_keeps_work_volume_of_waiting_task(self):
        h = self.sq.label
        fake, removed = self._clean(False, {"OMI-104"})
        self.assertEqual(fake.named("rm"), [["docker", "rm", "-f", "omi-104-ws-gate", "omi-105-ws-gate"]])
        self.assertEqual(fake.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-omi-105-work"]])
        self.assertEqual(removed, ["container omi-104-ws-gate", "container omi-105-ws-gate", f"volume omi-{h}-omi-105-work"])
        fake, removed = self._clean(True, {"OMI-104"})
        self.assertEqual(fake.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-eng-home", f"omi-{h}-rev-home",
                                                    f"omi-{h}-omi-104-work", f"omi-{h}-omi-105-work"]])
        fake, _ = self._clean(False, set())   # nothing waits: the sessions go too
        self.assertEqual(len(fake.named("volume rm")[0]), 7)
        for c in fake.calls:
            if c[1] == "ps" or c[1:3] == ["volume", "ls"]:
                self.assertIn(f"label=omi.squad={h}", c)


class CleanWaiting(unittest.TestCase):
    """`clean` and a task that waits for main with a stored session (OMI-68)."""

    def setUp(self):
        from fake_squad import FakeSquad
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        self.board, self.sq = self.fake.board, self.fake.sq
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer", None, None)
        self.board.move_status("OMI-2", "blocked")
        state = RunState(self.sq).load("OMI-2")
        state["reviewer_session"] = "r-1"
        RunState(self.sq).save("OMI-2", state)
        h = self.sq.label
        self.docker = FakeDocker({("docker", "ps"): (0, "omi-2-ws-engineer-x\n"),
                                  ("docker", "volume", "ls"): (0, f"omi-{h}-eng-home\nomi-{h}-omi-2-work\n"
                                                                  f"omi-{h}-omi-3-work\n")})

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def clean(self, *flags):
        with mock.patch.object(docker_cli, "run", self.docker), \
                mock.patch.object(DockerContainers, "stop_all", _real_stop_all):
            return run_cli(self.sq.root, "clean", *flags)

    def test_clean_keeps_volumes_of_a_waiting_task(self):
        code, out, err = self.clean()
        self.assertEqual(code, 0, err)
        h = self.sq.label
        self.assertEqual(self.docker.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-omi-3-work"]])
        self.assertIn("OMI-2", out)
        self.assertIn("session volumes kept", out)
        self.assertEqual(RunState(self.sq).load("OMI-2")["engineer_session"], "s-1")

    def test_clean_all_clears_the_sessions_and_says_so(self):
        code, out, err = self.clean("--all")
        self.assertEqual(code, 0, err)
        h = self.sq.label
        self.assertEqual(self.docker.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-eng-home",
                                                           f"omi-{h}-omi-2-work", f"omi-{h}-omi-3-work"]])
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["engineer_session"], state["reviewer_session"]), (None, None))
        self.assertIn("OMI-2", out)
        self.assertIn("sessions cleared", out)

    def test_clean_without_waiting_task_removes_volumes(self):
        self.board.move_status("OMI-2", "todo")
        code, out, err = self.clean()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.docker.named("volume rm")[0]), 6)   # home and both work volumes

    def test_cli_clean_keeps_waiting_task_work_volume(self):
        # Catches: `clean` deleting the uncommitted work of a task that waits for main.
        code, out, err = self.clean("--json")
        self.assertEqual(code, 0, err)
        h = self.sq.label
        self.assertEqual(self.docker.named("rm"), [["docker", "rm", "-f", "omi-2-ws-engineer-x"]])
        removed = [c for c in self.docker.named("volume rm") for c in c[3:]]
        self.assertNotIn(f"omi-{h}-omi-2-work", removed)
        self.assertNotIn(f"omi-{h}-eng-home", removed)
        self.assertIn(f"omi-{h}-omi-3-work", removed)


class CliUpDownClean(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = make_root(self.tmp / "ws", {"version": 1, "skills": {
            "apps": [{"path": "sandbox/api", "stack": "go", "database": "postgres"}]}})
        self.sq = settings_file.load(self.root)
        env = {"CLAUDE_CODE_OAUTH_TOKEN": "sekret", "OMI_SKILLS_DIR": str(SKILLS)}
        self._env = mock.patch.dict(os.environ, env)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_cli_up_down_clean(self):
        # Catches: the Docker-down message lost or wrapped by the CLI, or a wrong exit code.
        from helpers import run_cli
        with mock.patch.object(docker_cli, "run", FakeDocker({("docker", "info"): (1, "")})):
            code, out, err = run_cli(self.root, "up")
        self.assertEqual((code, err.strip()), (3, docker_cli.DAEMON_DOWN))
        fake = FakeDocker({("docker", "ps"): (0, "omi-7-ws-gate\n"), ("docker", "volume", "ls"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            code, out, err = run_cli(self.root, "clean", "--json")
        self.assertEqual(code, 0, err)
        self.assertIn("container omi-7-ws-gate", out)
        fake = FakeDocker({("docker", "ps"): (0, "omi-7-ws-gate\n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(run_cli(self.root, "down")[0], 0)
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-gate"]])   # stops, removes nothing
        self.assertEqual(fake.named("rm") + fake.named("volume rm"), [])

if __name__ == "__main__":
    unittest.main()
