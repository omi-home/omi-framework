"""Docker CLI runner: daemon probe, timeout wrapping, env by name only."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, FakeDocker, make_root
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain.errors import InfraError

SKILLS = PLUGIN.parent / "omi-skills"


class Cli(unittest.TestCase):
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

    def test_daemon_down_message(self):
        fake = FakeDocker({("docker", "info"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake):
            with self.assertRaises(InfraError) as ctx:
                docker_cli.ensure_daemon()
        self.assertEqual(str(ctx.exception), "Docker daemon không chạy: mở Docker Desktop rồi chạy lại")

    def test_exec_timeout_is_docker_timeout(self):
        # Catches: a harness timeout surfacing only as a plain InfraError, so agent_run cannot tell a hung run
        # (stalled) from a broken Docker (infra).
        def fake_subprocess(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
        with mock.patch.object(docker_cli.subprocess, "run", fake_subprocess):
            with self.assertRaises(docker_cli.DockerTimeout) as ctx:
                DockerContainers(self.sq).exec_("omi-7-ws-engineer-x", ["claude", "-p", "x"], timeout=3600)
        self.assertIsInstance(ctx.exception, InfraError)
        self.assertEqual(str(ctx.exception), "docker exec timed out after 3600 s")

    def test_timeout_keeps_partial_output(self):
        # Catches: a timed-out call's partial stdout/stderr dropped with `from None`, so a stalled run leaves
        # nothing for main to read. TimeoutExpired carries bytes even in text mode (subprocess.run text=True):
        # the exception carries them decoded, like a CompletedProcess's stdout.
        def fake_subprocess(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"), output=b"partial stdout\n",
                                            stderr=b"partial stderr\n")
        with mock.patch.object(docker_cli.subprocess, "run", fake_subprocess):
            with self.assertRaises(docker_cli.DockerTimeout) as ctx:
                DockerContainers(self.sq).exec_("omi-7-ws-engineer-x", ["claude", "-p", "x"], timeout=3600)
        self.assertEqual(ctx.exception.stdout, "partial stdout\n")
        self.assertEqual(ctx.exception.stderr, "partial stderr\n")
        self.assertEqual(str(ctx.exception), "docker exec timed out after 3600 s")

    def test_exec_env_by_name_only(self):
        # Catches: the secret in argv (process lists, logs) instead of the docker client's env.
        calls = []

        def fake_subprocess(argv, **kwargs):
            calls.append((argv, kwargs.get("env")))
            return subprocess.CompletedProcess(argv, 0, "", "")

        with mock.patch.object(docker_cli.subprocess, "run", fake_subprocess):
            DockerContainers(self.sq).exec_("omi-7-ws-engineer-x", ["claude", "-p", "x"], env={"CLAUDE_CODE_OAUTH_TOKEN": "tok-123"})
        argv, env = calls[-1]
        self.assertEqual(argv[:4], ["docker", "exec", "-e", "CLAUDE_CODE_OAUTH_TOKEN"])
        self.assertFalse(any("tok-123" in part for part in argv))
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "tok-123")
        self.assertIn("PATH", env)   # the docker client still finds its config
        with mock.patch.object(docker_cli.subprocess, "run", fake_subprocess):
            DockerContainers(self.sq).exec_("omi-7-ws-engineer-x", ["git", "status"])
        self.assertIsNone(calls[-1][1])   # no env: inherit as before


if __name__ == "__main__":
    unittest.main()
