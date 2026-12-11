"""Docker runner: argv it sends (patched runner, no Docker needed), images, build context, cleanup by label."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_root  # first: puts scripts/ on sys.path
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness
from omi_squad import docker, runs
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.domain.errors import ConfigError, InfraError

SKILLS = PLUGIN.parent / "omi-skills"
LAYER = "RUN echo other-harness-layer"


def other_harness(case):
    """Register a second adapter "other" with its own image layer for the test."""
    other = mock.Mock(wraps=claudecode, NAME="other", HOME="/home/node/.other", IMAGE_LAYER=LAYER)
    other.pack_skills = mock.Mock()
    case.enterContext(mock.patch.dict(harness.ADAPTERS, {"other": other}))
    return other


class FakeDocker:
    """Records argv; `answers` maps an argv prefix (tuple) to (returncode, stdout)."""

    def __init__(self, answers=None):
        self.calls, self.inputs, self.answers = [], [], answers or {}

    def __call__(self, argv, *, input=None, check=True, timeout=None, env=None):
        self.calls.append(list(argv))
        self.inputs.append(input)
        code, out = 0, ""
        for prefix, answer in self.answers.items():
            if tuple(argv[:len(prefix)]) == prefix:
                code, out = answer
                break
        if code and check:
            raise InfraError(f"docker {argv[1]} failed")
        return subprocess.CompletedProcess(argv, code, out, "")

    def named(self, verb):
        return [c for c in self.calls if c[1:2] == [verb] or c[1:3] == verb.split()]


class Docker(unittest.TestCase):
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
        with mock.patch.object(docker, "run", fake):
            with self.assertRaises(InfraError) as ctx:
                docker.ensure_daemon()
        self.assertEqual(str(ctx.exception), "Docker daemon không chạy: mở Docker Desktop rồi chạy lại")

    def test_exec_timeout_is_docker_timeout(self):
        # Catches: a harness timeout surfacing only as a plain InfraError, so agent_run cannot tell a hung run
        # (stalled) from a broken Docker (infra).
        def fake_subprocess(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
        with mock.patch.object(docker.subprocess, "run", fake_subprocess):
            with self.assertRaises(docker.DockerTimeout) as ctx:
                docker.exec_(self.sq, "omi-7-ws-engineer-x", ["claude", "-p", "x"], timeout=3600)
        self.assertIsInstance(ctx.exception, InfraError)
        self.assertEqual(str(ctx.exception), "docker exec timed out after 3600 s")

    def test_timeout_keeps_partial_output(self):
        # Catches: a timed-out call's partial stdout/stderr dropped with `from None`, so a stalled run leaves
        # nothing for main to read. TimeoutExpired carries bytes even in text mode (subprocess.run text=True):
        # the exception carries them decoded, like a CompletedProcess's stdout.
        def fake_subprocess(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"), output=b"partial stdout\n",
                                            stderr=b"partial stderr\n")
        with mock.patch.object(docker.subprocess, "run", fake_subprocess):
            with self.assertRaises(docker.DockerTimeout) as ctx:
                docker.exec_(self.sq, "omi-7-ws-engineer-x", ["claude", "-p", "x"], timeout=3600)
        self.assertEqual(ctx.exception.stdout, "partial stdout\n")
        self.assertEqual(ctx.exception.stderr, "partial stderr\n")
        self.assertEqual(str(ctx.exception), "docker exec timed out after 3600 s")

    def test_plugin_stack_has_no_layer(self):
        self.assertEqual(docker.stacks_of([{"path": "fw", "stack": "plugin"}]), [])

    def test_stacks_and_image_name(self):
        self.assertEqual(docker.stacks_of([{"stack": "go", "database": "postgres"}, {"stack": "nextjs"}]),
                         ["go", "postgres"])
        self.assertEqual(docker.stacks_of([{"stack": "react"}]), [])
        name = docker.image_name(self.sq, "0.5.0", "0.1.0")
        self.assertRegex(name, r"^omi-agent-go-postgres:[0-9a-f]{12}$")
        self.assertNotEqual(name, docker.image_name(self.sq, "0.5.0", "0.1.1"))
        self.assertNotEqual(name, docker.image_name(self.sq, "0.5.1", "0.1.0"))
        with self.assertRaises(ConfigError) as ctx:
            docker.stacks_of([{"stack": "go"}, {"stack": "rust"}])
        self.assertIn("skills.apps[1].stack 'rust'", str(ctx.exception))

    def test_dockerfile_ends_as_node(self):
        text = docker.dockerfile(["go"])
        first = next(line for line in text.splitlines() if line.strip() and not line.startswith("#"))
        self.assertTrue(first.startswith("FROM "), first)
        self.assertIn("/usr/local/go", text)
        self.assertEqual(text.strip().splitlines()[-2:], ["USER node", "WORKDIR /ws"])

    def test_base_image_has_pytest_xdist(self):
        # Catches: a gate that cannot run the parallel Python verify command.
        for stacks in ([], ["go"]):
            text = docker.dockerfile(stacks)
            self.assertIn("pytest-xdist>=3.2", text)
            self.assertLess(text.index("pytest-xdist"), text.rindex("USER node"))   # last USER: the header comment says it too

    def test_build_context_role_skills(self):
        jobs = self.tmp / "jobs"
        jobs.mkdir()
        (jobs / "gate_job.py").write_text("", encoding="utf-8")
        dest = self.root / ".omi" / "squad" / "build"
        with mock.patch.object(docker, "JOBS_DIR", jobs):
            docker.build_context(self.sq, dest)
        self.assertEqual(sorted(os.listdir(dest / "omi/engineer/skills")),
                         ["backend", "commit", "database", "debug", "e2e", "execute", "lean", "ui-design"])
        self.assertEqual(sorted(os.listdir(dest / "omi/reviewer/skills")), ["audit", "review"])
        self.assertEqual(sorted(os.listdir(dest / "omi/quality-control-engineer/skills")), ["e2e", "quality-control"])
        self.assertEqual(len(os.listdir(dest / "omi/skills/skills")), 16)
        self.assertTrue((dest / "omi/engineer/hooks").is_dir())
        self.assertTrue((dest / "omi/jobs/gate_job.py").exists())
        self.assertTrue((dest / "Dockerfile").exists())
        self.assertFalse(any("__pycache__" in str(p) or "/tests/" in p.as_posix() for p in dest.rglob("*")))

    def test_browser_variant(self):
        self.assertEqual(docker.image_name(self.sq, "0.5.0", "0.1.0"),
                         "omi-agent-go-postgres:629ced2bd630")
        self.assertNotEqual(docker.image_name(self.sq, "0.5.0", "0.1.0"),
                            docker.image_name(self.sq, "0.5.0", "0.1.0", extra=("browser",)))
        text = docker.dockerfile([], extra=("browser",))
        self.assertIn("playwright", text.lower())
        self.assertLess(text.lower().index("playwright"), text.rindex("USER node"))
        self.assertNotIn("playwright", docker.dockerfile([]).lower())

    def test_browser_layer_installs_for_all_users(self):
        # Catches: the layer installing browsers as root into /root/.cache/ms-playwright, so the
        # container's `node` user (the agent) cannot launch them; or an unpinned/*latest playwright
        # whose browser build does not match @playwright/cli's bundled playwright-core.
        text = docker.dockerfile([], extra=("browser",))
        env_at = text.index("ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright")
        install_at = text.index("playwright install")
        self.assertLess(env_at, install_at)
        install = next(line for line in text.splitlines()
                       if "npm install" in line and "-g" in line and "playwright" in line)
        self.assertRegex(install, r"playwright@\d")
        self.assertIn("@playwright/cli@0.1.25", install)
        self.assertTrue(any("chmod" in line and "/ms-playwright" in line or
                            "chown" in line and "/ms-playwright" in line
                            for line in text.splitlines()), text)
        self.assertNotIn("npx --yes playwright", text)

    def test_rebuild_removes_old_images_and_containers(self):
        # Catches: an image rebuild leaving the old multi-GB image behind, or pruning outside our label.
        h = self.sq.label
        fake = FakeDocker({("docker", "image", "inspect"): (1, ""), ("docker", "ps"): (0, f"omi-{h}-gate\n"),
                           ("docker", "image", "ls"): (0, "omi-agent-go-postgres:old111111111\n")})
        jobs = self.tmp / "jobs"
        jobs.mkdir()
        with mock.patch.object(docker, "run", fake), mock.patch.object(docker, "JOBS_DIR", jobs):
            docker.ensure_image(self.sq)   # the old slot containers carry the label: they go (migration)
        self.assertIn(["docker", "rm", "-f", f"omi-{h}-gate"], fake.calls)
        verbs = [c[1] if c[1] not in ("image", "builder", "volume") else " ".join(c[1:3]) for c in fake.calls]
        build_at, rmi_at, prune_at = verbs.index("build"), verbs.index("rmi"), verbs.index("builder prune")
        self.assertLess(build_at, rmi_at)
        self.assertLess(rmi_at, prune_at)
        self.assertEqual(fake.calls[rmi_at][2:], ["omi-agent-go-postgres:old111111111"])
        self.assertIn(f"label=omi.squad={h}", fake.calls[prune_at])
        self.assertIn(f"omi.squad={h}", fake.calls[build_at])
        self.assertFalse(any(c[1:3] == ["system", "prune"] for c in fake.calls))

    def test_layer_only_in_its_image(self):
        # Catches: one harness's install lines leaking into every image (Claude Code images grow for nothing).
        other_harness(self)
        self.assertNotIn(LAYER, docker.dockerfile(["go"]))
        self.assertEqual(docker.dockerfile(["go"]), docker.dockerfile(["go"], "claudecode"))
        text = docker.dockerfile(["go"], "other")
        self.assertIn(LAYER, text)
        self.assertLess(text.index(LAYER), text.rindex("USER node"))
        base = docker.image_name(self.sq, "0.5.0", "0.1.0")
        self.assertEqual(base, docker.image_name(self.sq, "0.5.0", "0.1.0", "claudecode"))
        self.assertRegex(docker.image_name(self.sq, "0.5.0", "0.1.0", "other"),
                         r"^omi-agent-go-postgres-other:[0-9a-f]{12}$")

    def test_opencode_image(self):
        # Catches: OpenCode's install missing from its image, or leaking into the Claude Code one.
        self.assertRegex(docker.image_name(self.sq, "0.5.0", "0.1.0", "opencode").split(":")[0], r"-opencode$")
        text = docker.dockerfile(["go"], "opencode")
        self.assertIn("opencode-ai@${OPENCODE_VERSION}", text)
        self.assertIn("OPENCODE_VERSION=1.19.6", text)
        self.assertLess(text.index("OPENCODE_VERSION=1.19.6"), text.rindex("USER node"))
        self.assertNotIn("opencode", docker.dockerfile(["go"]))

    def test_build_context_packs_every_harness(self):
        other = other_harness(self)
        with self._fake_jobs():
            docker.build_context(self.sq, self.tmp / "ctx", "other")
        self.assertEqual(sorted(c.args[1] for c in other.pack_skills.call_args_list),
                         ["engineer", "quality-control-engineer", "reviewer"])
        self.assertIn(LAYER, (self.tmp / "ctx" / "Dockerfile").read_text(encoding="utf-8"))
        self.assertTrue((self.tmp / "ctx" / "omi" / "engineer" / "skills" / "execute").is_dir())   # claudecode's

    def test_rebuild_keeps_other_harness_image(self):
        # Catches: building one harness's image deleting the other harness's current image.
        other_harness(self)
        versions = docker.versions(self.sq)
        base, mine = docker.image_name(self.sq, *versions), docker.image_name(self.sq, *versions, "other")
        stale = "omi-agent-go-postgres:old111111111"
        answers = {("docker", "image", "inspect", mine): (1, ""), ("docker", "ps"): (0, ""),
                   ("docker", "image", "ls"): (0, f"{base}\n{mine}\n{stale}\n")}
        fake = FakeDocker(answers)
        with mock.patch.object(docker, "run", fake), self._fake_jobs():
            self.assertEqual(docker.ensure_image(self.sq, "other"), mine)
        self.assertEqual(fake.named("rmi"), [["docker", "rmi", stale]])
        self.assertEqual(fake.named("build")[0][3], mine)

    def test_rebuild_keeps_browser_image_and_its_container(self):
        # Catches: a build while quality control runs (a harness layer built on first need, a
        # version bump) treating the browser-image container as stale: `docker rm -f` mid-run
        # and `docker rmi` of the browser image under it.
        versions = docker.versions(self.sq)
        qc = docker.image_name(self.sq, *versions, "claudecode", ("browser",))
        oc = docker.image_name(self.sq, *versions, "opencode", ("browser",))
        stale = "omi-agent-go-postgres:old111111111"
        answers = {("docker", "image", "inspect"): (1, ""),
                   ("docker", "ps"): (0, f"omi-qc-ws-quality-control-engineer-1 {qc}\n"
                                        f"omi-qc2-ws-quality-control-engineer-2 {oc}\n"
                                        f"omi-old-ws-gate {stale}\n"),
                   ("docker", "image", "ls"): (0, f"{qc}\n{oc}\n{stale}\n")}
        fake = FakeDocker(answers)
        with mock.patch.object(docker, "run", fake), self._fake_jobs():
            docker.ensure_image(self.sq)   # building the base image while quality control runs
        self.assertEqual(fake.named("rm"), [["docker", "rm", "-f", "omi-old-ws-gate"]])
        self.assertEqual(fake.named("rmi"), [["docker", "rmi", stale]])

    def _fake_jobs(self):
        jobs = self.tmp / "jobs"
        jobs.mkdir(exist_ok=True)
        return mock.patch.object(docker, "JOBS_DIR", jobs)

    def test_waiting_command_skips_build_when_image_appears(self):
        # Catches: the late command rebuilding and removing the early one's containers.
        lock = docker.squad_dir(self.sq) / "build.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("")
        answers = iter([1, 0])

        class Fake(FakeDocker):
            def __call__(s, argv, **kw):
                if argv[:3] == ["docker", "image", "inspect"]:
                    s.calls.append(list(argv))
                    return subprocess.CompletedProcess(argv, next(answers), "", "")
                return super().__call__(argv, **kw)

        fake = Fake()
        with mock.patch.object(docker, "run", fake), mock.patch.object(docker.time, "sleep"):
            image = docker.ensure_image(self.sq)
        self.assertTrue(image.startswith("omi-agent-"))
        for verb in ("build", "rm", "rmi"):
            self.assertEqual(fake.named(verb), [])
        self.assertTrue(lock.exists())   # not ours: left alone

    def test_stale_lock_is_taken(self):
        lock = docker.squad_dir(self.sq) / "build.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("")
        old = lock.stat().st_mtime - 31 * 60
        os.utime(lock, (old, old))
        fake = FakeDocker({("docker", "image", "inspect"): (1, "")})
        with mock.patch.object(docker, "run", fake), self._fake_jobs(), mock.patch.object(docker.time, "sleep"):
            docker.ensure_image(self.sq)
        self.assertEqual(len(fake.named("build")), 1)
        self.assertFalse(lock.exists())

    def test_stale_takeover_loses_to_fresh_lock(self):
        # Catches: deleting a lock another command created after our mtime check, so two builds run.
        lock = docker.squad_dir(self.sq) / "build.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("")
        old = lock.stat().st_mtime - 31 * 60
        os.utime(lock, (old, old))
        real_rename, swapped = os.rename, []

        def rename(src, dst):
            if not swapped:   # between the mtime check and the takeover another command replaces the lock
                swapped.append(1)
                lock.unlink()
                lock.write_text("")
            real_rename(src, dst)

        def sleep(_):
            lock.unlink(missing_ok=True)   # the other command finishes

        fake = FakeDocker({("docker", "image", "inspect"): (1, "")})
        with mock.patch.object(docker, "run", fake), self._fake_jobs(), \
                mock.patch.object(docker.time, "sleep", sleep), mock.patch.object(docker.os, "rename", rename):
            docker.ensure_image(self.sq)
        self.assertEqual(len(fake.named("build")), 1)
        self.assertEqual(list(lock.parent.glob("build.lock*")), [])

    def test_fresh_lock_put_back_never_overwrites_a_new_one(self):
        # Catches: a third command's lock, created while ours was moved aside, overwritten by the put-back (F-43).
        lock = docker.squad_dir(self.sq) / "build.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("first")   # fresh: _take_stale gives it back
        real_link = os.link

        def link(src, dst):
            lock.write_text("third")   # a third command creates the lock in the gap
            return real_link(src, dst)
        with mock.patch.object(docker.os, "link", link):
            self.assertFalse(docker._take_stale(lock))
        self.assertEqual(lock.read_text(), "third")
        self.assertEqual(list(lock.parent.glob("build.lock.stale-*")), [])

    def test_lock_wait_limit(self):
        lock = docker.squad_dir(self.sq) / "build.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("")
        fake = FakeDocker({("docker", "image", "inspect"): (1, "")})
        with mock.patch.object(docker, "run", fake), mock.patch.object(docker.time, "sleep"), \
                mock.patch.object(docker, "LOCK_WAIT", 3):
            with self.assertRaises(InfraError) as ctx:
                docker.ensure_image(self.sq)
        self.assertIn("image build lock held", str(ctx.exception))

    def test_lock_released_when_build_fails(self):
        fake = FakeDocker({("docker", "image", "inspect"): (1, ""), ("docker", "build"): (1, "")})
        with mock.patch.object(docker, "run", fake), self._fake_jobs():
            with self.assertRaises(InfraError):
                docker.ensure_image(self.sq)
        self.assertFalse((docker.squad_dir(self.sq) / "build.lock").exists())
        self.assertEqual(list(docker.squad_dir(self.sq).glob("build-*")), [])

    def test_build_folder_removed_after_build(self):
        fake = FakeDocker({("docker", "image", "inspect"): (1, "")})
        with mock.patch.object(docker, "run", fake), self._fake_jobs():
            docker.ensure_image(self.sq)
        self.assertEqual(len(fake.named("build")), 1)
        self.assertEqual(list(docker.squad_dir(self.sq).glob("build-*")), [])
        self.assertFalse((docker.squad_dir(self.sq) / "build.lock").exists())

    def test_write_file_uses_stdin(self):
        fake = FakeDocker()
        with mock.patch.object(docker, "run", fake):
            docker.write_file(self.sq, "omi-7-ws-engineer-x", "/ws/.claude/AGENTS.md", "role text")
        self.assertEqual(fake.inputs[-1], "role text")
        self.assertNotIn("role text", " ".join(fake.calls[-1]))
        self.assertEqual(fake.calls[-1][:5], ["docker", "exec", "-i", "-u", "node"])

    def test_exec_argv(self):
        fake = FakeDocker()
        with mock.patch.object(docker, "run", fake):
            docker.exec_(self.sq, "omi-7-ws-gate", ["git", "status"], workdir="/ws/sandbox/api")
        self.assertEqual(fake.calls[-1], ["docker", "exec", "-u", "node", "-w", "/ws/sandbox/api",
                                          "omi-7-ws-gate", "git", "status"])

    def test_exec_env_by_name_only(self):
        # Catches: the secret in argv (process lists, logs) instead of the docker client's env.
        calls = []

        def fake_subprocess(argv, **kwargs):
            calls.append((argv, kwargs.get("env")))
            return subprocess.CompletedProcess(argv, 0, "", "")

        with mock.patch.object(docker.subprocess, "run", fake_subprocess):
            docker.exec_(self.sq, "omi-7-ws-engineer-x", ["claude", "-p", "x"], env={"CLAUDE_CODE_OAUTH_TOKEN": "tok-123"})
        argv, env = calls[-1]
        self.assertEqual(argv[:4], ["docker", "exec", "-e", "CLAUDE_CODE_OAUTH_TOKEN"])
        self.assertFalse(any("tok-123" in part for part in argv))
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "tok-123")
        self.assertIn("PATH", env)   # the docker client still finds its config
        with mock.patch.object(docker.subprocess, "run", fake_subprocess):
            docker.exec_(self.sq, "omi-7-ws-engineer-x", ["git", "status"])
        self.assertIsNone(calls[-1][1])   # no env: inherit as before

    def test_resources(self):
        fake = FakeDocker({("docker", "ps"): (0, "a\nb\n"), ("docker", "volume", "ls"): (0, "v\n"),
                           ("docker", "image", "ls"): (0, "id1\nid2\n"),
                           ("docker", "image", "inspect"): (0, "100\n250\n")})
        with mock.patch.object(docker, "run", fake):
            self.assertEqual(docker.resources(self.sq), {"containers": 2, "volumes": 1, "image_bytes": 350})

    def test_cli_up_down_clean(self):
        # Catches: the Docker-down message lost or wrapped by the CLI, or a wrong exit code.
        from helpers import run_cli
        with mock.patch.object(docker, "run", FakeDocker({("docker", "info"): (1, "")})):
            code, out, err = run_cli(self.root, "up")
        self.assertEqual((code, err.strip()), (3, docker.DAEMON_DOWN))
        fake = FakeDocker({("docker", "ps"): (0, "omi-7-ws-gate\n"), ("docker", "volume", "ls"): (0, "")})
        with mock.patch.object(docker, "run", fake):
            code, out, err = run_cli(self.root, "clean", "--json")
        self.assertEqual(code, 0, err)
        self.assertIn("container omi-7-ws-gate", out)
        fake = FakeDocker({("docker", "ps"): (0, "omi-7-ws-gate\n")})
        with mock.patch.object(docker, "run", fake):
            self.assertEqual(run_cli(self.root, "down")[0], 0)
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-gate"]])   # stops, removes nothing
        self.assertEqual(fake.named("rm") + fake.named("volume rm"), [])

class TaskContainers(unittest.TestCase):
    """Per-task groups: names, ensure, stop, remove_group, on_home, clean with keep_tasks (no Docker needed)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {
            "apps": [{"path": "sandbox/api", "stack": "go"}]}})
        self.sq = settings_file.load(self.root)
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()
        self.image = docker.image_name(self.sq, *docker.versions(self.sq))

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_names(self):
        self.assertEqual(docker.slug("My Work_2"), "my-work-2")
        self.assertEqual(docker.slug("--A..b--"), "a-b")
        self.assertEqual(docker.display_name("engineer-deep", "claude-opus-5-5", "high"),
                         "engineer-deep-opus-5-5-high")
        self.assertEqual(docker.display_name("engineer-alt", "kimi-k2", "medium"), "engineer-alt-kimi-k2-medium")
        self.assertEqual(docker.workspace_name(self.sq), "ws")
        self.assertEqual(docker.group(self.sq, "OMI-104"), "omi-104-ws")
        self.assertEqual(docker.group(self.sq, "release"), "release-ws")

    def test_container_name_is_what_ensure_creates(self):
        # Catches: callers (stop, rm) building a name by hand that drifts from the one `ensure` creates.
        with mock.patch.object(docker, "run", FakeDocker({("docker", "ps"): (0, "")})):
            name = docker.ensure(self.sq, "OMI-104", "gate", home=None, work=False)
        self.assertEqual(name, docker.container_name(self.sq, "OMI-104", "gate"))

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
            with mock.patch.object(docker, "run", FakeDocker({("docker", "ps"): (0, "")})):
                names.append(docker.ensure(sq, "OMI-104", "engineer-sonnet-5-5-medium", home=None, work=False))
        self.assertNotEqual(names[0], names[1])

    def test_ensure_creates_with_labels_and_work_volume(self):
        fake = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker, "run", fake):
            name = docker.ensure(self.sq, "OMI-104", "engineer-sonnet-5-5-medium", home="eng", work=True)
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
        fake = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker, "run", fake):
            name = docker.ensure(self.sq, "OMI-7", "gate", home=None, work=False)
        self.assertEqual(name, f"omi-7-ws-gate-{self.sq.label[:6]}")
        argv = fake.named("run")[0]
        mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
        self.assertEqual([m.split(":")[-1] for m in mounts], ["/hub", "/runs"])
        self.assertEqual(fake.named("volume create"), [])

    def test_ensure_reuses_running_and_starts_stopped(self):
        name = f"omi-104-ws-engineer-sonnet-5-5-medium-{self.sq.label[:6]}"
        running = FakeDocker({("docker", "ps", "-a"): (0, f"{name}\n"), ("docker", "ps"): (0, f"{name}\n")})
        with mock.patch.object(docker, "run", running):
            self.assertEqual(docker.ensure(self.sq, "OMI-104", "engineer-sonnet-5-5-medium",
                                           home="eng", work=True), name)
        self.assertEqual((running.named("run"), running.named("start")), ([], []))
        stopped = FakeDocker({("docker", "ps", "-a"): (0, f"{name}\n"), ("docker", "ps"): (0, "")})
        with mock.patch.object(docker, "run", stopped):
            docker.ensure(self.sq, "OMI-104", "engineer-sonnet-5-5-medium", home="eng", work=True)
        self.assertEqual(stopped.named("run"), [])
        self.assertEqual(stopped.named("start"), [["docker", "start", name]])
        for c in running.calls + stopped.calls:
            if c[1] == "ps":
                self.assertIn(f"label=omi.squad={self.sq.label}", c)

    def test_stop_and_stop_all(self):
        fake = FakeDocker({("docker", "ps"): (1, "")})
        with mock.patch.object(docker, "run", fake):
            docker.stop(self.sq, "omi-7-ws-gate")   # a failed stop does not raise
        self.assertEqual(fake.calls, [["docker", "stop", "omi-7-ws-gate"]])
        fake = FakeDocker({("docker", "ps"): (0, "omi-7-ws-gate\nomi-8-ws-gate\n")})
        with mock.patch.object(docker, "run", fake):
            docker.stop_all(self.sq)
        ps = fake.named("ps")[0]
        self.assertNotIn("-a", ps)
        self.assertIn(f"label=omi.squad={self.sq.label}", ps)
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-gate", "omi-8-ws-gate"]])
        empty = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker, "run", empty):
            docker.stop_all(self.sq)
        self.assertEqual(empty.named("stop"), [])

    def test_stop_all_keeps_owners(self):
        ps = "omi-7-ws-engineer-x OMI-7\nomi-3-ws-reviewer-y OMI-3\n"
        fake = FakeDocker({("docker", "ps"): (0, ps)})
        with mock.patch.object(docker, "run", fake):
            docker.stop_all(self.sq, keep={"OMI-3"})
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-engineer-x"]])
        fake = FakeDocker({("docker", "ps"): (0, ps)})
        with mock.patch.object(docker, "run", fake):
            docker.stop_all(self.sq)
        self.assertEqual(fake.named("stop"), [["docker", "stop", "omi-7-ws-engineer-x", "omi-3-ws-reviewer-y"]])

    def test_remove_group_only_that_task(self):
        fake = FakeDocker({("docker", "ps"): (0, "omi-104-ws-gate\nomi-104-ws-engineer-x\n")})
        with mock.patch.object(docker, "run", fake):
            docker.remove_group(self.sq, "OMI-104")
        ps = fake.named("ps")[0]
        self.assertIn("-a", ps)
        self.assertIn(f"label=omi.squad={self.sq.label}", ps)
        self.assertIn("label=omi.task=OMI-104", ps)
        self.assertEqual(fake.named("rm"), [["docker", "rm", "-f", "omi-104-ws-gate", "omi-104-ws-engineer-x"]])
        self.assertEqual(fake.named("volume rm"), [["docker", "volume", "rm", f"omi-{self.sq.label}-omi-104-work"]])

    def test_remove_group_without_containers(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "volume", "rm"): (1, "")})
        with mock.patch.object(docker, "run", fake):
            docker.remove_group(self.sq, "OMI-104")   # no work volume: not an error
        self.assertEqual(fake.named("rm"), [])

    def test_owners_merges_container_and_volume_labels(self):
        # Catches: a hand-closed task whose containers were removed but whose work volume stayed (or the reverse)
        # never being offered for cleanup, or one owner listed twice.
        fake = FakeDocker({("docker", "ps"): (0, "c1 OMI-7\nc2 OMI-8\nc3\n"),
                           ("docker", "volume", "ls"): (0, f"v1 OMI-8\nv2 OMI-9\nv3 \n")})
        with mock.patch.object(docker, "run", fake):
            self.assertEqual(docker.owners(self.sq), {"OMI-7", "OMI-8", "OMI-9"})
        ps = fake.named("ps")[0]
        self.assertIn("-a", ps)
        self.assertIn(f"label=omi.squad={self.sq.label}", ps)
        ls = fake.named("volume ls")[0]
        self.assertIn(f"label=omi.squad={self.sq.label}", ls)

    def test_owners_empty(self):
        fake = FakeDocker({("docker", "ps"): (0, ""), ("docker", "volume", "ls"): (0, "")})
        with mock.patch.object(docker, "run", fake):
            self.assertEqual(docker.owners(self.sq), set())

    def test_on_home(self):
        fake = FakeDocker()
        with mock.patch.object(docker, "run", fake):
            docker.on_home(self.sq, "rev", ["sh", "-c", "rm -f x"])
        h = self.sq.label
        self.assertEqual(fake.calls, [["docker", "volume", "create", "--label", f"omi.squad={h}", f"omi-{h}-rev-home"],
                                      ["docker", "run", "--rm", "-u", "node", "-v",
                                       f"omi-{self.sq.label}-rev-home:/home/node/.claude",
                                       self.image, "sh", "-c", "rm -f x"]])

    def test_display_name_carries_harness(self):
        # Catches: a profile switched to another harness reusing the old harness's container name.
        self.assertEqual(docker.display_name("eng-x", "m1", "medium"), "eng-x-m1-medium")
        self.assertEqual(docker.display_name("eng-x", "m1", "medium", "opencode"), "eng-x-m1-medium-opencode")

    def test_on_home_uses_base_image(self):
        # Catches: a session-volume cleanup building (or running) a harness image that only exists for its runs.
        fake = FakeDocker()
        with mock.patch.object(docker, "run", fake):
            docker.on_home(self.sq, "eng", ["sh", "-c", "rm -f x"], "opencode")
        base = docker.image_name(self.sq, *docker.versions(self.sq))
        self.assertEqual(fake.named("build"), [])
        home = harness.adapter("opencode").HOME
        self.assertEqual(fake.named("run"), [["docker", "run", "--rm", "-u", "node", "-v",
                                              f"omi-{self.sq.label}-opencode-eng-home:{home}",
                                              base, "sh", "-c", "rm -f x"]])

    def test_home_volume_names(self):
        # Catches: Claude Code session volumes renamed (sessions lost) or two harnesses sharing one session store.
        other_harness(self)
        self.assertEqual(docker._home_volume(self.sq, "eng"), f"omi-{self.sq.label}-eng-home")
        self.assertEqual(docker._home_volume(self.sq, "eng", "claudecode"), f"omi-{self.sq.label}-eng-home")
        self.assertEqual(docker._home_volume(self.sq, "eng", "other"), f"omi-{self.sq.label}-other-eng-home")

    def test_ensure_mounts_the_harness_home(self):
        other_harness(self)
        fake = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker, "run", fake):
            docker.ensure(self.sq, "OMI-104", "engineer-x", home="eng", work=True, harness="other")
        argv = fake.named("run")[0]
        self.assertIn(f"omi-{self.sq.label}-other-eng-home:/home/node/.other", argv)
        self.assertEqual(argv[-3], docker.image_name(self.sq, *docker.versions(self.sq), "other"))

    def test_ensure_with_extra_uses_the_extra_image(self):
        # Catches: a container asked for an extra layer (the browser image) started from the base image.
        fake = FakeDocker({("docker", "ps"): (0, "")})
        with mock.patch.object(docker, "run", fake):
            docker.ensure(self.sq, "OMI-104", "quality-control-engineer-x", home="rev", work=False,
                          extra=("browser",))
        argv = fake.named("run")[0]
        expected = docker.image_name(self.sq, *docker.versions(self.sq), "claudecode", ("browser",))
        self.assertNotEqual(expected, self.image)
        self.assertEqual(argv[-3:], [expected, "sleep", "infinity"])

    def test_clean_keeps_every_harness_home(self):
        other_harness(self)
        h = self.sq.label
        fake = FakeDocker({("docker", "ps"): (0, ""),
                           ("docker", "volume", "ls"): (0, f"omi-{h}-eng-home\nomi-{h}-other-rev-home\n"
                                                           f"omi-{h}-omi-105-work\n")})
        with mock.patch.object(docker, "run", fake):
            docker.clean(self.sq, False, {"OMI-104"})
        self.assertEqual(fake.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-omi-105-work"]])

    def test_exec_by_container_name(self):
        fake = FakeDocker()
        with mock.patch.object(docker, "run", fake):
            docker.exec_(self.sq, "omi-7-ws-gate", ["git", "status"])
            docker.write_file(self.sq, "omi-7-ws-gate", "/ws/x", "t")
        self.assertEqual(fake.calls[0][6], "omi-7-ws-gate")
        self.assertEqual(fake.calls[1][5], "omi-7-ws-gate")

    def _clean(self, all_, keep_tasks):
        h = self.sq.label
        fake = FakeDocker({("docker", "ps"): (0, "omi-104-ws-gate\nomi-105-ws-gate\n"),
                           ("docker", "volume", "ls"): (0, f"omi-{h}-eng-home\nomi-{h}-rev-home\n"
                                                           f"omi-{h}-omi-104-work\nomi-{h}-omi-105-work\n"),
                           ("docker", "image", "ls"): (0, "")})
        with mock.patch.object(docker, "run", fake):
            removed = docker.clean(self.sq, all_, keep_tasks)
        return fake, removed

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
        runs.dispatch(self.sq, self.board, "OMI-2", "engineer", None, None)
        self.board.move_status("OMI-2", "blocked")
        state = runs.load_state(self.sq.root, "OMI-2")
        state["reviewer_session"] = "r-1"
        runs.save_state(self.sq.root, "OMI-2", state)
        h = self.sq.label
        self.docker = FakeDocker({("docker", "ps"): (0, "omi-2-ws-engineer-x\n"),
                                  ("docker", "volume", "ls"): (0, f"omi-{h}-eng-home\nomi-{h}-omi-2-work\n"
                                                                  f"omi-{h}-omi-3-work\n")})

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def clean(self, *flags):
        from helpers import run_cli
        with mock.patch.object(docker, "run", self.docker), mock.patch.object(docker, "stop_all", STOP_ALL):
            return run_cli(self.sq.root, "clean", *flags)

    def test_clean_keeps_volumes_of_a_waiting_task(self):
        code, out, err = self.clean()
        self.assertEqual(code, 0, err)
        h = self.sq.label
        self.assertEqual(self.docker.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-omi-3-work"]])
        self.assertIn("OMI-2", out)
        self.assertIn("session volumes kept", out)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["engineer_session"], "s-1")

    def test_clean_all_clears_the_sessions_and_says_so(self):
        code, out, err = self.clean("--all")
        self.assertEqual(code, 0, err)
        h = self.sq.label
        self.assertEqual(self.docker.named("volume rm"), [["docker", "volume", "rm", f"omi-{h}-eng-home",
                                                           f"omi-{h}-omi-2-work", f"omi-{h}-omi-3-work"]])
        state = runs.load_state(self.sq.root, "OMI-2")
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


STOP_ALL = docker.stop_all   # the real one: FakeSquad wraps it


if __name__ == "__main__":
    unittest.main()
