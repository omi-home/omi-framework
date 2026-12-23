"""The host's Docker for the quality control container: the path Docker knows, the probes, the run arguments."""
import csv
import dataclasses
import tempfile
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest import mock

from helpers import FakeDocker
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker import host_access
from omi_squad.shared.domain.errors import InfraError
from omi_squad.shared.domain.squad import Squad

SOCKET_MOUNT = "type=bind,source=/var/run/docker.sock,target=/var/run/docker.sock"
GID_PROBE = ("docker", "run", "--rm", "--mount", SOCKET_MOUNT, "img:1", "stat")
UNREACHABLE = "quality_control_docker is on but the host's Docker socket cannot be reached: "


class DockerPath(unittest.TestCase):
    def test_windows_drive_becomes_the_docker_desktop_path(self):
        # Catches: a container started by the agent mounting an empty folder because the host does not know the path.
        self.assertEqual(host_access.docker_path(PureWindowsPath("E:\\a\\B"), "win32"), "/run/desktop/mnt/host/e/a/B")
        self.assertEqual(host_access.docker_path("c:/Dự án/x", "win32"), "/run/desktop/mnt/host/c/Dự án/x")

    def test_other_platforms_keep_the_path(self):
        for platform in ("linux", "darwin"):
            with self.subTest(platform):
                self.assertEqual(host_access.docker_path(PurePosixPath("/home/u/A b"), platform), "/home/u/A b")

    def test_windows_path_without_a_drive_letter_is_refused(self):
        for path in ("\\\\server\\share\\ws", "\\a\\b"):
            with self.subTest(path), self.assertRaises(InfraError) as ctx:
                host_access.docker_path(path, "win32")
            self.assertIn(path, str(ctx.exception))


class RunArgs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x", quality_control_docker=True)
        self.scratch = Path(self._tmp.name) / ".omi" / "squad" / "qc-work" / "OMI-9"

    def run_args(self, answers):
        self.fake = FakeDocker(answers)
        with mock.patch.object(docker_cli, "run", self.fake), \
                mock.patch.object(host_access, "docker_path", return_value="/docker/knows/OMI-9") as docker_path:
            args = host_access.run_args(self.sq, "OMI-9", "img:1")
        docker_path.assert_called_once_with(self.scratch)
        return args

    def test_socket_group_and_scratch(self):
        # Catches: `-v` creating a folder where the socket is missing, node outside the socket's group, or the
        # scratch folder mounted at a path the Docker host does not know.
        args = self.run_args({GID_PROBE: (0, "998\n")})
        self.assertEqual(args, ["--mount", SOCKET_MOUNT,
                                "--mount", f"type=bind,source={self.scratch},target=/docker/knows/OMI-9",
                                "--group-add", "998", "-e", "OMI_QC_SCRATCH=/docker/knows/OMI-9"])
        self.assertTrue(self.scratch.is_dir())
        self.assertEqual(self.fake.calls, [
            [*GID_PROBE, "-c", "%g", "/var/run/docker.sock"],
            ["docker", "run", "--rm", "-u", "node", *args, "img:1",
             "docker", "version", "--format", "{{.Server.Version}}"]])

    def test_a_comma_in_the_workspace_path_stays_in_its_field(self):
        # Catches: `--mount`, parsed as CSV, splitting the source at the comma, so the socket seems unreachable.
        self.sq = dataclasses.replace(self.sq, root=Path(self._tmp.name) / "Work, old")
        self.scratch = self.sq.root / ".omi" / "squad" / "qc-work" / "OMI-9"
        args = self.run_args({GID_PROBE: (0, "998\n")})
        self.assertEqual(next(csv.reader([args[3]])), ["type=bind", f"source={self.scratch}",
                                                        "target=/docker/knows/OMI-9"])

    def test_a_failing_probe_names_the_setting(self):
        # Catches: an agent started without the Docker it was promised, or an error that does not say why.
        node_probe = ("docker", "run", "--rm", "-u", "node")
        for name, answers, error in (
                ("no socket", {GID_PROBE: (125, "")}, "docker run failed"),
                ("no gid", {GID_PROBE: (0, "")}, "no group id for /var/run/docker.sock"),
                ("no server", {GID_PROBE: (0, "998\n"), node_probe: (1, "")}, "docker run failed")):
            with self.subTest(name), self.assertRaises(InfraError) as ctx:
                self.run_args(answers)
            self.assertEqual(str(ctx.exception), UNREACHABLE + error)


if __name__ == "__main__":
    unittest.main()
