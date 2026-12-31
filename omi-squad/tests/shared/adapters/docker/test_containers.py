"""Docker containers: ensure/stop/owners/on_home/exec_/write_file/resources on the adapter."""
import dataclasses
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, FakeDocker, make_root
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker import containers as containers_mod
from omi_squad.shared.adapters.docker import images as images_mod
from omi_squad.shared.adapters.docker import volumes as volumes_mod
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness
from omi_squad.shared.domain import naming
from omi_squad.shared.domain.errors import InfraError

SKILLS = PLUGIN.parent / "omi-skills"
LAYER = "RUN echo other-harness-layer"


def other_harness(case):
    """Register a second adapter "other" with its own image layer for the test."""
    other = mock.Mock(wraps=claudecode, NAME="other", HOME="/home/node/.other", IMAGE_LAYER=LAYER)
    other.pack_skills = mock.Mock()
    case.enterContext(mock.patch.dict(harness.ADAPTERS, {"other": other}))
    return other


class Containers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {
            "apps": [{"path": "sandbox/api", "stack": "go"}]}})
        self.sq = settings_file.load(self.root)
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()
        self.image = images_mod.image_name(self.sq, *images_mod.versions(self.sq))

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def containers(self):
        return DockerContainers(self.sq)

    def test_write_file_uses_stdin(self):
        fake = FakeDocker()
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().write_file("omi-7-ws-engineer-x", "/ws/.claude/AGENTS.md", "role text")
        self.assertEqual(fake.inputs[-1], "role text")
        self.assertNotIn("role text", " ".join(fake.calls[-1]))
        self.assertEqual(fake.calls[-1][:5], ["docker", "exec", "-i", "-u", "node"])

    def test_work_containers_asks_for_the_owners_that_mount_its_work_volume(self):
        # Catches: a stopped engineer container missed (no -a), or the gate's and reviewer's containers returned.
        fake = FakeDocker({("docker", "ps"): (0, "omi-7-ws-eng-a\nomi-7-ws-eng-b\n")})
        with mock.patch.object(docker_cli, "run", fake):
            names = self.containers().work_containers("OMI-7")
        self.assertEqual(names, ["omi-7-ws-eng-a", "omi-7-ws-eng-b"])
        self.assertEqual(fake.calls, [[
            "docker", "ps", "-a", "--filter", f"label=omi.squad={self.sq.label}", "--filter", "label=omi.task=OMI-7",
            "--filter", f"volume=omi-{self.sq.label}-omi-7-work", "--format", "{{.Names}}"]])

    def test_start_argv(self):
        fake = FakeDocker()
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().start("omi-7-ws-eng-a")
        self.assertEqual(fake.calls, [["docker", "start", "omi-7-ws-eng-a"]])

    def test_exec_argv(self):
        fake = FakeDocker()
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().exec_("omi-7-ws-gate", ["git", "status"], workdir="/ws/sandbox/api")
        self.assertEqual(fake.calls[-1], ["docker", "exec", "-u", "node", "-w", "/ws/sandbox/api",
                                          "omi-7-ws-gate", "git", "status"])

    def test_remove_group_removes_volumes(self):
        fake = FakeDocker({("docker", "ps"): (0, "omi-104-ws-gate\n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().remove_group("OMI-104")
        self.assertEqual(fake.named("rm"), [["docker", "rm", "-f", "omi-104-ws-gate"]])
        self.assertEqual(fake.named("volume rm"), [["docker", "volume", "rm", f"omi-{self.sq.label}-omi-104-work"]])

    def test_resources(self):
        fake = FakeDocker({("docker", "ps"): (0, "a\nb\n"), ("docker", "volume", "ls"): (0, "v\n"),
                           ("docker", "image", "ls"): (0, "id1\nid2\n"),
                           ("docker", "image", "inspect"): (0, "100\n250\n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(self.containers().resources(), {"containers": 2, "volumes": 1, "image_bytes": 350})

    def test_container_names_carry_workspace_label(self):
        # Catches: two workspaces whose folders share a name clashing on `docker run --name`.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        other_root = make_root(Path(tmp.name) / "ws", {"version": 1, "skills": {
            "apps": [{"path": "sandbox/api", "stack": "go", "database": "postgres"}]}})
        other = settings_file.load(other_root)
        self.assertNotEqual(self.sq.label, other.label)
        names = []
        for sq in (self.sq, other):
            with mock.patch.object(docker_cli, "run", FakeDocker({("docker", "ps"): (0, "")})):
                names.append(DockerContainers(sq).ensure("OMI-104", "engineer-sonnet-5-5-medium", home=None, work=False))
        self.assertNotEqual(names[0], names[1])

    def test_container_name_is_what_ensure_creates(self):
        # Catches: callers (stop, rm) building a name by hand that drifts from the one `ensure` creates.
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "info"): (0, "14\n")})
        with mock.patch.object(docker_cli, "run", fake):
            name = self.containers().ensure("OMI-104", "gate", home=None, work=False)
        self.assertEqual(name, naming.container_name(self.sq, "OMI-104", "gate"))

    def test_ensure_creates_with_labels_and_work_volume(self):
        fake = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            name = self.containers().ensure("OMI-104", "engineer-sonnet-5-5-medium", home="eng", work=True)
        self.assertEqual(name, f"omi-104-ws-engineer-sonnet-5-5-medium-{self.sq.label[:6]}")
        argv = fake.named("run")[0]
        self.assertEqual(argv[:5], ["docker", "run", "-d", "--name", name])
        for label in ("com.docker.compose.project=omi-104-ws", "com.docker.compose.service=engineer-sonnet-5-5-medium",
                      "omi.task=OMI-104", f"omi.squad={self.sq.label}"):
            self.assertIn(label, argv)
        self.assertIn(f"omi-{self.sq.label}-omi-104-work:/ws", argv)
        self.assertIn(f"omi-{self.sq.label}-eng-home:/home/node/.claude", argv)
        self.assertEqual(argv[-3:], [self.image, "sleep", "infinity"])
        self.assertNotIn("-e", argv)
        self.assertIn("--init", argv)   # sleep as PID 1 ignores SIGTERM: every `docker stop` would wait 10 s
        volumes = {c[-1]: c for c in fake.named("volume create")}
        self.assertEqual(set(volumes), {f"omi-{self.sq.label}-omi-104-work", f"omi-{self.sq.label}-eng-home"})
        h = self.sq.label
        self.assertEqual(volumes[f"omi-{h}-eng-home"],   # shared by every task: no task label
                         ["docker", "volume", "create", "--label", f"omi.squad={h}", f"omi-{h}-eng-home"])
        self.assertEqual(volumes[f"omi-{h}-omi-104-work"],
                         ["docker", "volume", "create", "--label", f"omi.squad={h}", "--label", "omi.task=OMI-104",
                          f"omi-{h}-omi-104-work"])

    def test_ensure_gate_mounts_no_home_or_work(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "info"): (0, "14\n")})
        with mock.patch.object(docker_cli, "run", fake):
            name = self.containers().ensure("OMI-7", "gate", home=None, work=False)
        self.assertEqual(name, f"omi-7-ws-gate-{self.sq.label[:6]}")
        argv = fake.named("run")[0]
        mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
        self.assertEqual([m.split(":")[-1] for m in mounts], ["/hub", "/runs"])
        self.assertEqual(fake.named("volume create"), [])

    def test_gate_gets_a_cpu_limit(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "info"): (0, "14\n")})
        with mock.patch.object(containers_mod, "_CPUS", None), \
                mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(docker_cli, "run", fake):
            os.environ.pop("OMI_GATE_CPUS", None)
            self.containers().ensure("OMI-7", "gate", home=None, work=False)
        argv = fake.named("run")[0]
        at = argv.index("--cpus")
        self.assertEqual(argv[at:at + 4], ["--cpus", "4", "-e", "OMI_CPUS=4"])
        self.assertEqual(fake.named("info"), [["docker", "info", "--format", "{{.NCPU}}"]])

    def test_gate_cpu_limit_can_be_set_from_the_host(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "info"): (0, "14\n")})
        with mock.patch.object(containers_mod, "_CPUS", None), \
                mock.patch.dict(os.environ, {"OMI_GATE_CPUS": "6"}), \
                mock.patch.object(docker_cli, "run", fake):
            self.containers().ensure("OMI-7", "gate", home=None, work=False)
        argv = fake.named("run")[0]
        at = argv.index("--cpus")
        self.assertEqual(argv[at:at + 4], ["--cpus", "6", "-e", "OMI_CPUS=6"])

    def test_engineer_gets_no_cpu_limit(self):
        for display, kwargs in (("engineer-x", {"home": "eng", "work": True}),
                                ("reviewer-x", {"home": "rev", "work": False})):
            with self.subTest(display=display):
                fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "info"): (0, "14\n")})
                with mock.patch.object(containers_mod, "_CPUS", None), \
                        mock.patch.object(docker_cli, "run", fake):
                    self.containers().ensure("OMI-7", display, **kwargs)
                argv = fake.named("run")[0]
                self.assertNotIn("--cpus", argv)
                self.assertFalse(any(a.startswith("OMI_CPUS=") for a in argv))
                self.assertEqual(fake.named("info"), [])

    def test_host_cpus_reads_a_whole_number_from_docker_info(self):
        fake = FakeDocker({("docker", "info"): (0, "14\n")})
        with mock.patch.object(containers_mod, "_CPUS", None), mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(containers_mod._host_cpus(), 14)
        self.assertEqual(fake.calls, [["docker", "info", "--format", "{{.NCPU}}"]])

    def test_host_cpus_rejects_a_bad_docker_info(self):
        for output in ("", "0", "x"):
            with self.subTest(output=output):
                fake = FakeDocker({("docker", "info"): (0, output)})
                with mock.patch.object(containers_mod, "_CPUS", None), \
                        mock.patch.object(docker_cli, "run", fake):
                    with self.assertRaisesRegex(InfraError, "^docker info: no CPU count$"):
                        containers_mod._host_cpus()

    def test_host_cpus_are_read_once(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "info"): (0, "14\n")})
        with mock.patch.object(containers_mod, "_CPUS", None), \
                mock.patch.object(docker_cli, "run", fake):
            self.containers().ensure("OMI-7", "gate", home=None, work=False)
            self.containers().ensure("OMI-8", "gate", home=None, work=False)
        self.assertEqual(len(fake.named("info")), 1)

    def test_ensure_reuses_running_and_starts_stopped(self):
        name = f"omi-104-ws-engineer-sonnet-5-5-medium-{self.sq.label[:6]}"
        running = FakeDocker({("docker", "ps", "-a"): (0, f"{name}\n"), ("docker", "ps"): (0, f"{name}\n")})
        with mock.patch.object(docker_cli, "run", running):
            self.assertEqual(self.containers().ensure("OMI-104", "engineer-sonnet-5-5-medium",
                                           home="eng", work=True), name)
        self.assertEqual((running.named("run"), running.named("start")), ([], []))
        stopped = FakeDocker({("docker", "ps", "-a"): (0, f"{name}\n"), ("docker", "ps"): (0, "")})
        with mock.patch.object(docker_cli, "run", stopped):
            self.containers().ensure("OMI-104", "engineer-sonnet-5-5-medium", home="eng", work=True)
        self.assertEqual(stopped.named("run"), [])
        self.assertEqual(stopped.named("start"), [["docker", "start", name]])
        for c in running.calls + stopped.calls:
            if c[1] == "ps":
                self.assertIn(f"label=omi.squad={self.sq.label}", c)

    def test_stop_and_stop_all(self):
        fake = FakeDocker({("docker", "ps"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().stop("omi-7-ws-gate")   # a failed stop does not raise
        self.assertEqual(fake.calls, [["docker", "stop", "omi-7-ws-gate"]])
        fake = FakeDocker({("docker", "ps"): (0, "omi-7-ws-gate\nomi-8-ws-gate\n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().stop_all()
        ps = fake.named("ps")[0]
        self.assertNotIn("-a", ps)
        self.assertIn(f"label=omi.squad={self.sq.label}", ps)
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-gate", "omi-8-ws-gate"]])
        empty = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker_cli, "run", empty):
            self.containers().stop_all()
        self.assertEqual(empty.named("stop"), [])

    def test_stop_all_keeps_owners(self):
        ps = "omi-7-ws-engineer-x OMI-7\nomi-3-ws-reviewer-y OMI-3\n"
        fake = FakeDocker({("docker", "ps"): (0, ps)})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().stop_all(keep={"OMI-3"})
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-engineer-x"]])
        fake = FakeDocker({("docker", "ps"): (0, ps)})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().stop_all()
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-engineer-x", "omi-3-ws-reviewer-y"]])

    def test_owners_merges_container_and_volume_labels(self):
        # Catches: a hand-closed task whose containers were removed but whose work volume stayed (or the reverse)
        # never being offered for cleanup, or one owner listed twice.
        fake = FakeDocker({("docker", "ps"): (0, "c1 OMI-7\nc2 OMI-8\nc3\n"),
                           ("docker", "volume", "ls"): (0, f"v1 OMI-8\nv2 OMI-9\nv3 \n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(self.containers().owners(), {"OMI-7", "OMI-8", "OMI-9"})
        ps = fake.named("ps")[0]
        self.assertIn("-a", ps)
        self.assertIn(f"label=omi.squad={self.sq.label}", ps)
        ls = fake.named("volume ls")[0]
        self.assertIn(f"label=omi.squad={self.sq.label}", ls)

    def test_owners_empty(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "volume", "ls"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(self.containers().owners(), set())

    def test_on_home(self):
        fake = FakeDocker()
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().on_home("rev", ["sh", "-c", "rm -f x"])
        h = self.sq.label
        self.assertEqual(fake.calls, [["docker", "volume", "create", "--label", f"omi.squad={h}", f"omi-{h}-rev-home"],
                                      ["docker", "run", "--rm", "-u", "node", "-v",
                                       f"omi-{self.sq.label}-rev-home:/home/node/.claude",
                                       self.image, "sh", "-c", "rm -f x"]])

    def test_on_home_uses_base_image(self):
        # Catches: a session-volume cleanup building (or running) a harness image that only exists for its runs.
        fake = FakeDocker()
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().on_home("eng", ["sh", "-c", "rm -f x"], "opencode")
        base = images_mod.image_name(self.sq, *images_mod.versions(self.sq))
        self.assertEqual(fake.named("build"), [])
        home = harness.adapter("opencode").HOME
        self.assertEqual(fake.named("run"), [["docker", "run", "--rm", "-u", "node", "-v",
                                              f"omi-{self.sq.label}-opencode-eng-home:{home}",
                                              base, "sh", "-c", "rm -f x"]])

    def test_home_volume_names(self):
        # Catches: Claude Code session volumes renamed (sessions lost) or two harnesses sharing one session store.
        other_harness(self)
        self.assertEqual(volumes_mod.home_volume(self.sq, "eng"), f"omi-{self.sq.label}-eng-home")
        self.assertEqual(volumes_mod.home_volume(self.sq, "eng", "claudecode"), f"omi-{self.sq.label}-eng-home")
        self.assertEqual(volumes_mod.home_volume(self.sq, "eng", "other"), f"omi-{self.sq.label}-other-eng-home")

    def test_ensure_mounts_the_harness_home(self):
        other_harness(self)
        fake = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().ensure("OMI-104", "engineer-x", home="eng", work=True, harness="other")
        argv = fake.named("run")[0]
        self.assertIn(f"omi-{self.sq.label}-other-eng-home:/home/node/.other", argv)
        self.assertEqual(argv[-3], images_mod.image_name(self.sq, *images_mod.versions(self.sq), "other"))

    def test_ensure_with_extra_uses_the_extra_image(self):
        # Catches: a container asked for an extra layer (the browser image) started from the base image.
        fake = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().ensure("OMI-104", "quality-control-engineer-x", home="rev", work=False,
                          extra=("browser",))
        argv = fake.named("run")[0]
        expected = images_mod.image_name(self.sq, *images_mod.versions(self.sq), "claudecode", ("browser",))
        self.assertNotEqual(expected, self.image)
        self.assertEqual(argv[-3:], [expected, "sleep", "infinity"])

    def test_ensure_with_the_docker_layer_gives_the_host_docker(self):
        # Catches: the client in the image but no socket, group or scratch folder to use it with.
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "run", "--rm", "--mount"): (0, "998\n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().ensure("OMI-9", "quality-control-engineer-x", home="rev", work=False,
                                     extra=("browser", "docker-cli"))
        argv = next(c for c in fake.named("run") if "--name" in c)
        image = images_mod.image_name(self.sq, *images_mod.versions(self.sq), "claudecode", ("browser", "docker-cli"))
        self.assertEqual(argv[-3:], [image, "sleep", "infinity"])
        self.assertIn("type=bind,source=/var/run/docker.sock,target=/var/run/docker.sock", argv)
        self.assertEqual(argv[argv.index("--group-add") + 1], "998")
        scratch = self.root.resolve() / ".omi" / "squad" / "qc-work" / "OMI-9"
        self.assertTrue(any(a.startswith(f"type=bind,source={scratch},target=") for a in argv), argv)
        self.assertTrue(argv[argv.index("-e") + 1].startswith("OMI_QC_SCRATCH="))

    def test_ensure_reuses_a_container_with_the_docker_layer_unprobed(self):
        # Catches: probes (two throwaway containers) run again for a container that already has its access.
        extra = ("browser", "docker-cli")
        name = naming.container_name(self.sq, "OMI-9", "qc")
        image = images_mod.image_name(self.sq, *images_mod.versions(self.sq), "claudecode", extra)
        fake = FakeDocker({("docker", "ps"): (0, f"{name}\n"), ("docker", "inspect"): (0, f"{image}\n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(self.containers().ensure("OMI-9", "qc", home="rev", work=False, extra=extra), name)
        self.assertEqual((fake.named("run"), fake.named("rm")), ([], []))

    def test_no_other_container_gets_the_host_docker(self):
        # Catches: the setting itself, or another layer, opening the host to an engineer, reviewer or gate.
        for on in (False, True):
            sq = dataclasses.replace(self.sq, quality_control_docker=on)
            for display, kwargs in (("engineer-x", {"home": "eng", "work": True}),
                                    ("reviewer-x", {"home": "rev", "work": False}),
                                    ("gate", {"home": None, "work": False}),
                                    ("gate", {"home": None, "work": False, "extra": ("browser",)}),
                                    ("quality-control-engineer-x", {"home": "rev", "work": False,
                                                                    "extra": ("browser",)})):
                with self.subTest(on=on, display=display, **kwargs):
                    fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "info"): (0, "14\n")})
                    with mock.patch.object(docker_cli, "run", fake):
                        DockerContainers(sq).ensure("OMI-9", display, **kwargs)
                    self.assertEqual(len(fake.named("run")), 1)
                    text = " ".join(fake.named("run")[0])
                    for word in ("docker.sock", "OMI_QC_SCRATCH", "docker-cli", "--group-add"):
                        self.assertNotIn(word, text)

    def test_ensure_recreates_gate_container_for_browser_layer(self):
        # Catches: a gate container created from the base image reused for a later web gate, so the
        # browser smoke test dies with "playwright cannot be imported" and the engineer cannot fix it.
        name = f"omi-104-ws-gate-{self.sq.label[:6]}"
        expected = images_mod.image_name(self.sq, *images_mod.versions(self.sq), "claudecode", ("browser",))
        fake = FakeDocker({("docker", "ps", "-a"): (0, f"{name}\n"), ("docker", "ps"): (0, f"{name}\n"),
                           ("docker", "info"): (0, "14\n"),
                           ("docker", "inspect"): (0, f"{self.image}\n"),
                           ("docker", "image", "inspect"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(self.containers().ensure("OMI-104", "gate", home=None, work=False,
                                                      extra=("browser",)), name)
        self.assertIn(["docker", "rm", "-f", name], fake.calls)
        argv = fake.named("run")[0]
        self.assertEqual(argv[-3:], [expected, "sleep", "infinity"])

    def test_ensure_recreates_when_inspect_prints_nothing(self):
        # Catches: an empty inspect (container gone between ps -a and inspect) raising IndexError
        # instead of recreating the container.
        name = f"omi-104-ws-gate-{self.sq.label[:6]}"
        expected = images_mod.image_name(self.sq, *images_mod.versions(self.sq), "claudecode", ("browser",))
        fake = FakeDocker({("docker", "ps", "-a"): (0, f"{name}\n"), ("docker", "ps"): (0, f"{name}\n"),
                           ("docker", "info"): (0, "14\n"),
                           ("docker", "inspect"): (0, ""),
                           ("docker", "image", "inspect"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(self.containers().ensure("OMI-104", "gate", home=None, work=False,
                                                      extra=("browser",)), name)
        self.assertIn(["docker", "rm", "-f", name], fake.calls)
        argv = fake.named("run")[0]
        self.assertEqual(argv[-3:], [expected, "sleep", "infinity"])

    def test_ensure_reuses_gate_container_without_extra(self):
        # Without `extra` the reuse is unchanged: a base-image gate container is running and stays.
        name = f"omi-104-ws-gate-{self.sq.label[:6]}"
        fake = FakeDocker({("docker", "ps", "-a"): (0, f"{name}\n"), ("docker", "ps"): (0, f"{name}\n")})
        with mock.patch.object(docker_cli, "run", fake):
            self.assertEqual(self.containers().ensure("OMI-104", "gate", home=None, work=False), name)
        self.assertEqual((fake.named("run"), fake.named("rm")), ([], []))

    def test_ensure_daemon_raises_when_down(self):
        # Catches: plan init starting against a stopped Docker daemon instead of refusing.
        fake = FakeDocker({("docker", "info"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake):
            with self.assertRaises(InfraError):
                self.containers().ensure_daemon()

    def test_ensure_daemon_ok_when_up(self):
        fake = FakeDocker({("docker", "info"): (0, "")})
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().ensure_daemon()

    def test_exec_by_container_name(self):
        fake = FakeDocker()
        with mock.patch.object(docker_cli, "run", fake):
            self.containers().exec_("omi-7-ws-gate", ["git", "status"])
            self.containers().write_file("omi-7-ws-gate", "/ws/x", "t")
        self.assertEqual(fake.calls[0][6], "omi-7-ws-gate")
        self.assertEqual(fake.calls[1][5], "omi-7-ws-gate")

if __name__ == "__main__":
    unittest.main()
