"""Docker images: dockerfile, image names, build context, ensure_image and its lock."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, FakeDocker, make_root
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker import images as images_mod
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness
from omi_squad.shared.domain.errors import ConfigError, InfraError

SKILLS = PLUGIN.parent / "omi-skills"
LINT = PLUGIN.parent / "omi-lint"
LAYER = "RUN echo other-harness-layer"
# The digest is a sha1 hex over a folder's content: 40 hex chars, or the empty hash for a folder
# that has nothing to hash (all ignored) -- used to tell versions() apart from a bare version.
EMPTY_SHA1 = "da39a3ee5e6b4b0d3255bfef95601890afd80709"
ENGINEER_VERIFY_LINE = ("- **Verify before claiming done.** Run the test files of your own task and the omi-lint "
                        "command at the end of your task packet's `## Files` section, read the output, and only "
                        "then say done, fixed or passing. The squad's gate runs the full suites: do not run them.")


def other_harness(case):
    """Register a second adapter "other" with its own image layer for the test."""
    other = mock.Mock(wraps=claudecode, NAME="other", HOME="/home/node/.other", IMAGE_LAYER=LAYER)
    other.pack_skills = mock.Mock()
    case.enterContext(mock.patch.dict(harness.ADAPTERS, {"other": other}))
    return other


class Images(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = make_root(self.tmp / "ws", {"version": 1, "skills": {
            "apps": [{"path": "sandbox/api", "stack": "go", "database": "postgres"}]}})
        self.sq = settings_file.load(self.root)
        env = {"CLAUDE_CODE_OAUTH_TOKEN": "sekret", "OMI_SKILLS_DIR": str(SKILLS),
               "OMI_LINT_DIR": str(LINT)}
        self._env = mock.patch.dict(os.environ, env)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _fake_jobs(self):
        jobs = self.tmp / "jobs"
        jobs.mkdir(exist_ok=True)
        return mock.patch.object(images_mod, "JOBS_DIR", jobs)

    STABLE_DIGEST = "x"   # versions() inside a patched ensure_image sees one digest, whatever JOBS_DIR is

    def _same_tag(self, fn):
        with mock.patch.object(images_mod, "content_digest", lambda p: self.STABLE_DIGEST):
            return fn()

    def _lock(self):
        return self.sq.root / ".omi" / "squad" / "build.lock"

    def _folder(self, name, files):
        folder = self.tmp / name
        folder.mkdir(parents=True, exist_ok=True)
        for rel, text in files.items():
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text)
        return folder

    def test_content_digest_follows_content(self):
        # Catches: a stale image reused after a skill file changed under the same plugin version,
        # a rename or an added file not changing the tag, an ignored folder leaking in (builds
        # rebuilt for nothing) or a real file leaking out (a changed image reused) -- the digest
        # names each file by its path relative to its entry, sorted, and skips what build_context
        # ignores: `__pycache__`, `tests`, `.git`, `*.pyc`.
        a = self._folder("a", {"skill.md": b"hello", "nested/x.py": b"x"})
        b = self._folder("b", {"skill.md": b"hello", "nested/x.py": b"x"})
        self.assertEqual(images_mod.content_digest((a,)), images_mod.content_digest((b,)))
        self.assertNotEqual(images_mod.content_digest((a,)), EMPTY_SHA1)
        changed = self._folder("c", {"skill.md": b"hellp", "nested/x.py": b"x"})
        self.assertNotEqual(images_mod.content_digest((a,)), images_mod.content_digest((changed,)))
        renamed = self._folder("d", {"other.md": b"hello", "nested/x.py": b"x"})
        self.assertNotEqual(images_mod.content_digest((a,)), images_mod.content_digest((renamed,)))
        added = self._folder("e", {"skill.md": b"hello", "nested/x.py": b"x", "extra.txt": b"y"})
        self.assertNotEqual(images_mod.content_digest((a,)), images_mod.content_digest((added,)))
        ignored = self._folder("f", {"skill.md": b"hello", "nested/x.py": b"x",
                                     "tests/t.md": b"changed", "__pycache__/x.pyc": b"z",
                                     "nested/junk.pyc": b"z", ".git/HEAD": b"z"})
        self.assertEqual(images_mod.content_digest((a,)), images_mod.content_digest((ignored,)))
        self.assertEqual(images_mod.content_digest((self._folder("empty", {}),)), EMPTY_SHA1)
        # The same file name in two entries is two pairs, not one: changing either one changes the digest.
        first = self._folder("first", {"same.txt": b"1"})
        second = self._folder("second", {"same.txt": b"2"})
        both = images_mod.content_digest((first, second))
        first_changed = self._folder("first2", {"same.txt": b"X"})
        second_changed = self._folder("second2", {"same.txt": b"Y"})
        self.assertNotEqual(both, images_mod.content_digest((first_changed, second)))
        self.assertNotEqual(both, images_mod.content_digest((first, second_changed)))
        self.assertNotEqual(both, images_mod.content_digest((first,)))
        self.assertNotEqual(both, images_mod.content_digest((second,)))
        single = self._folder("single", {"only.txt": b"one"})
        self.assertEqual(images_mod.content_digest((single,)),
                         images_mod.content_digest((single / "only.txt",)))   # a file entry hashes like its folder
        self.assertNotEqual(images_mod.content_digest((a, single)), images_mod.content_digest((a,)))

    def test_versions_name_the_content(self):
        # Catches: a skill or job file changing under the same version, so the tag reuses a stale
        # image (an added skill never ships, a changed verify line never ships). The first version
        # carries a digest of the omi-skills folder, the second a digest of what shapes the build
        # context on this side: JOBS_DIR, stacks.py, squad_core.py and the harness folder, the third
        # omi-lint's version and a digest of its folder.
        plugin = SKILLS / ".claude-plugin" / "plugin.json"
        same_version = json.loads(plugin.read_text(encoding="utf-8"))["version"]
        before = images_mod.versions(self.sq)
        self.assertEqual(len(before), 3)
        for version in before:
            self.assertIn("+", version)
        lint_version = json.loads((LINT / ".claude-plugin" / "plugin.json")
                                  .read_text(encoding="utf-8"))["version"]
        self.assertEqual(before[2].split("+")[0], lint_version)
        copy = self.tmp / "skills-copy"
        shutil.copytree(SKILLS, copy,
                        ignore=shutil.ignore_patterns("__pycache__", "tests", ".git", "*.pyc"))
        skills_md = next(copy.glob("skills/*/SKILL.md"))
        skills_md.write_bytes(skills_md.read_bytes() + b"\nchanged\n")
        with mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(copy)}):
            versions = images_mod.versions(self.sq)
        self.assertEqual(versions[0].split("+")[0], same_version)
        self.assertNotEqual(versions[0], before[0])
        self.assertNotEqual(images_mod.image_name(self.sq, *versions),
                            images_mod.image_name(self.sq, *before))
        jobs = self.tmp / "jobs2"
        jobs.mkdir()
        (jobs / "gate_job.py").write_text("x", encoding="utf-8")
        with mock.patch.object(images_mod, "JOBS_DIR", jobs):
            self.assertNotEqual(images_mod.versions(self.sq)[1], before[1])
        # Each other part of the second digest on its own copy: stacks.py, squad_core.py, harness/.
        shared = images_mod.SHARED_DIR
        for part in ("domain/stacks.py", "domain/squad_core.py", "adapters/harness"):
            with self.subTest(part=part):
                copy_dir = self.tmp / ("shared-" + part.replace("/", "-"))
                shutil.copytree(shared, copy_dir,
                                ignore=shutil.ignore_patterns("__pycache__", "tests", ".git", "*.pyc"))
                target = copy_dir / part
                if target.is_dir():
                    any_file = next(p for p in target.rglob("*") if p.is_file())
                    any_file.write_bytes(any_file.read_bytes() + b"\nchanged\n")
                else:
                    target.write_bytes(target.read_bytes() + b"\nchanged\n")
                with mock.patch.object(images_mod, "SHARED_DIR", copy_dir):
                    self.assertNotEqual(images_mod.versions(self.sq)[1], before[1])
        # omi-lint: another version, and a changed rule file under the same version, rebuild the
        # image; a changed test of omi-lint does not (the digest skips what build_context leaves out).
        copy = self.tmp / "lint-copy"
        shutil.copytree(LINT, copy,
                        ignore=shutil.ignore_patterns("__pycache__", "tests", ".git", "*.pyc"))
        bumped = copy / ".claude-plugin" / "plugin.json"
        bumped.write_text(json.dumps({**json.loads(bumped.read_text(encoding="utf-8")),
                                      "version": "9.9.9"}), encoding="utf-8")
        images_mod.content_digest.cache_clear()
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": str(copy)}):
            versions = images_mod.versions(self.sq)
        self.assertEqual(versions[2].split("+")[0], "9.9.9")
        self.assertNotEqual(versions[2], before[2])
        self.assertNotEqual(images_mod.image_name(self.sq, *versions),
                            images_mod.image_name(self.sq, *before))
        rule = next(p for p in copy.rglob("*.py") if "scripts" in p.relative_to(copy).parts
                    and "tests" not in p.relative_to(copy).parts)
        rule.write_bytes(rule.read_bytes() + b"\nchanged = True\n")
        bumped.write_text(json.dumps({**json.loads(bumped.read_text(encoding="utf-8")),
                                      "version": lint_version}), encoding="utf-8")
        # content_digest caches per folder per process: clear it, as a new command would, before
        # re-reading the folder after each change, or the cached digest hides the change.
        images_mod.content_digest.cache_clear()
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": str(copy)}):
            versions = images_mod.versions(self.sq)
        self.assertEqual(versions[2].split("+")[0], lint_version)
        self.assertNotEqual(versions[2], before[2])
        self.assertNotEqual(images_mod.image_name(self.sq, *versions),
                            images_mod.image_name(self.sq, *before))
        clean = versions[2]
        (copy / "tests").mkdir(exist_ok=True)
        (copy / "tests" / "test_changed.py").write_text("x = 1\n", encoding="utf-8")
        images_mod.content_digest.cache_clear()
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": str(copy)}):
            # A changed test of omi-lint leaves the third version (and the image name) alone.
            self.assertEqual(images_mod.versions(self.sq)[2], clean)
            self.assertEqual(images_mod.image_name(self.sq, *images_mod.versions(self.sq)),
                             images_mod.image_name(self.sq, *versions))

    def test_no_omi_lint_raises_config_error_before_build(self):
        # Catches: a run starting a container with no omi-lint (the gate then failing inside the
        # image, or silently), instead of stopping with the install command (exit 2).
        with mock.patch.object(settings_file, "PLUGIN_DIR", self.tmp / "lonely-squad"), \
                mock.patch.dict(os.environ, {"OMI_LINT_DIR": ""}):
            with mock.patch.object(images_mod, "locate_plugin",
                                   lambda name, root, var, home=Path.home():
                                   settings_file.locate_plugin(name, root, var, self.tmp / "nohome")):
                with self.assertRaises(ConfigError) as ctx:
                    images_mod.versions(self.sq)
                self.assertIn("omi-lint not found", str(ctx.exception))
                self.assertIn("claude plugin install omi-lint@omi-framework --scope project",
                              str(ctx.exception))

    def test_image_name(self):
        name = images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0")
        self.assertRegex(name, r"^omi-agent-go-postgres:[0-9a-f]{12}$")
        self.assertNotEqual(name, images_mod.image_name(self.sq, "0.5.0", "0.1.1", "0.1.0"))
        self.assertNotEqual(name, images_mod.image_name(self.sq, "0.5.1", "0.1.0", "0.1.0"))
        self.assertNotEqual(name, images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.1"))


    def test_dockerfile_ends_as_node(self):
        text = images_mod.dockerfile(["go"])
        first = next(line for line in text.splitlines() if line.strip() and not line.startswith("#"))
        self.assertTrue(first.startswith("FROM "), first)
        self.assertIn("/usr/local/go", text)
        self.assertEqual(text.strip().splitlines()[-2:], ["USER node", "WORKDIR /ws"])

    def test_base_image_has_pytest_xdist(self):
        # Catches: a gate that cannot run the parallel Python verify command, or pytest 8, which does
        # not know `faulthandler_exit_on_timeout`, so a hung test hangs instead of being stopped by name.
        for stacks in ([], ["go"]):
            text = images_mod.dockerfile(stacks)
            self.assertIn('"pytest>=9"', text)
            self.assertIn("pytest-xdist>=3.2", text)
            self.assertLess(text.index("pytest-xdist"), text.rindex("USER node"))   # last USER: the header comment says it too

    def test_go_image_has_pinned_checked_golangci_lint(self):
        # Catches: a Go image whose golangci-lint is unpinned (latest) or fetched without a
        # checksum, so a tampered/misbuilt download ships silently.
        text = images_mod.dockerfile(["go"])
        self.assertNotRegex(text, r"GOLANGCI_LINT_VERSION=.*latest")
        self.assertRegex(text, r"GOLANGCI_LINT_VERSION=v?2\.\d+\.\d+")
        hashes = re.findall(r"\b[0-9a-f]{64}\b", text)
        self.assertGreaterEqual(len(hashes), 2, text)
        self.assertIn("sha256sum -c", text)
        self.assertIn("golangci-lint", text)
        self.assertLess(text.index("GOLANGCI_LINT_VERSION"), text.rindex("USER node"))

    def test_build_context_role_skills(self):
        jobs = self.tmp / "jobs"
        jobs.mkdir()
        (jobs / "gate_job.py").write_text("", encoding="utf-8")
        dest = self.root / ".omi" / "squad" / "build"
        with mock.patch.object(images_mod, "JOBS_DIR", jobs):
            images_mod.build_context(self.sq, dest)
        self.assertEqual(sorted(os.listdir(dest / "omi/engineer/skills")),
                         ["backend", "commit", "database", "debug", "e2e", "execute", "lean", "ui-design"])
        self.assertEqual(sorted(os.listdir(dest / "omi/reviewer/skills")), ["audit", "review"])
        self.assertEqual(sorted(os.listdir(dest / "omi/quality-control-engineer/skills")), ["e2e", "quality-control"])
        self.assertEqual(len(os.listdir(dest / "omi/skills/skills")), 17)
        self.assertTrue((dest / "omi/engineer/hooks").is_dir())
        self.assertTrue((dest / "omi/jobs/gate_job.py").exists())
        self.assertTrue((dest / "Dockerfile").exists())
        self.assertFalse(any("__pycache__" in str(p) or "/tests/" in p.as_posix() for p in dest.rglob("*")))
        self.assertTrue((dest / "omi/omi-lint/scripts/omi-check.py").exists())
        self.assertFalse((dest / "omi/omi-lint/tests").exists())

    def test_build_context_gives_each_role_its_own_core(self):
        # Catches: a container agent reading the host's verify line (the project's full suites, with
        # literal `{verify}` / `{check}` under OpenCode) instead of the squad's rule, or its role's
        # copy rewriting omi/skills/core/core.md, which must stay as the source has it.
        dest = self.root / ".omi" / "squad" / "build"
        with self._fake_jobs():
            images_mod.build_context(self.sq, dest)
        engineer_core = (dest / "omi" / "engineer" / "core" / "core.md").read_text(encoding="utf-8")
        self.assertIn(ENGINEER_VERIFY_LINE, engineer_core.splitlines())
        self.assertNotIn("{verify}", engineer_core)
        self.assertNotIn("{check}", engineer_core)
        for role in ("reviewer", "quality-control-engineer"):
            with self.subTest(role=role):
                core = (dest / "omi" / role / "core" / "core.md").read_text(encoding="utf-8")
                self.assertNotIn("**Verify before claiming done.**", core)
                self.assertNotIn("{verify}", core)
                self.assertNotIn("{check}", core)
        for role in ("engineer", "reviewer", "quality-control-engineer"):
            with self.subTest(role=role):
                packed = (dest / "omi" / "opencode" / role / "opencode" / "core.md").read_text(encoding="utf-8")
                self.assertNotIn("{", packed)
        source = (SKILLS / "core" / "core.md").read_text(encoding="utf-8")
        self.assertEqual((dest / "omi" / "skills" / "core" / "core.md").read_text(encoding="utf-8"), source)

    def test_session_start_of_the_packed_engineer_prints_the_squads_line(self):
        # Catches: the SessionStart hook filling the packed engineer's `{verify}` with the project's
        # full suites, so a Claude Code engineer is told to run them itself instead of the gate.
        dest = self.root / ".omi" / "squad" / "build"
        with self._fake_jobs():
            images_mod.build_context(self.sq, dest)
        project = make_root(self.tmp / "project", {"version": 1, "skills": {
            "apps": [{"path": "api", "stack": "go", "verify": ["go test ./..."]}]}})
        (project / "api").mkdir(exist_ok=True)
        env = {k: v for k, v in os.environ.items() if k not in ("OMI_LINT_DIR", "HOME")}
        env.update({"HOME": str(self.tmp / "nohome"), "USERPROFILE": str(self.tmp / "nohome"),
                        "CLAUDE_PROJECT_DIR": str(project)})
        result = subprocess.run([sys.executable, str(dest / "omi" / "engineer" / "hooks" / "session_start.py")],
                                capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(ENGINEER_VERIFY_LINE, result.stdout.splitlines())
        self.assertNotIn("go test ./...", result.stdout)
        self.assertNotIn("omi-lint is not installed", result.stdout)

    def test_packed_session_start_prints_conventions_for_every_role(self):
        # Catches: in a container Claude Code gives the hook CLAUDE_PROJECT_DIR=/ws/<repo> but the
        # settings are in /ws, so the hook is silent and a Claude Code agent reads no conventions at
        # all; the packed command must force CLAUDE_PROJECT_DIR=/ws and print them for every role,
        # the engineer's with the squad's verify line, the others without one, none with a placeholder.
        dest = self.root / ".omi" / "squad" / "build"
        with self._fake_jobs():
            images_mod.build_context(self.sq, dest)
        project = make_root(self.tmp / "ws project", {"version": 1, "skills": {
            "apps": [{"path": "api", "stack": "go", "verify": ["go test ./..."]}]}})
        (project / "api").mkdir(exist_ok=True)
        for role in ("engineer", "reviewer", "quality-control-engineer"):
            with self.subTest(role=role):
                packed = json.loads((dest / "omi" / role / "hooks" / "hooks.json").read_text(encoding="utf-8"))
                commands = [hook["command"] for group in packed["hooks"]["SessionStart"] for hook in group["hooks"]]
                self.assertTrue(commands)
                for command in commands:
                    self.assertTrue(command.startswith("CLAUDE_PROJECT_DIR=/ws "), command)
                command = commands[0].replace("/ws", shlex.quote(project.as_posix()), 1)
                # No OMI_LINT_DIR and an empty HOME: the packed sibling at omi/omi-lint must be
                # what the hook finds, not an omi-lint installed on this machine.
                env = {k: v for k, v in os.environ.items() if k not in ("OMI_LINT_DIR", "HOME")}
                env.update({"HOME": str(self.tmp / "nohome"), "USERPROFILE": str(self.tmp / "nohome")})
                env.update({"CLAUDE_PLUGIN_ROOT": (dest / "omi" / role).as_posix(),
                            "CLAUDE_PROJECT_DIR": (project / "api").as_posix()})
                result = subprocess.run(["sh", "-c", command], capture_output=True, text=True,
                                        cwd=project / "api", env=env)
                self.assertEqual(result.returncode, 0, (command, result.stderr))
                self.assertIn("project conventions", result.stdout)
                self.assertNotIn("{", result.stdout)
                # Catches: omi-lint missing from the image (or its omi-lint.py), so every role
                # gets the not-installed notice. With OMI_LINT_DIR removed and HOME empty, only
                # the packed sibling folder beside the role's copy can be found.
                self.assertNotIn("omi-lint is not installed", result.stdout)
                if role == "engineer":
                    self.assertIn(ENGINEER_VERIFY_LINE, result.stdout.splitlines())
                    self.assertNotIn("go test ./...", result.stdout)
                else:
                    self.assertNotIn("**Verify before claiming done.**", result.stdout)

    def test_build_context_copies_entry_jobs(self):
        # Catches: the image losing a container job, or the CLI riding along into /opt/omi/jobs.
        dest = self.root / ".omi" / "squad" / "build"
        images_mod.build_context(self.sq, dest)
        jobs = dest / "omi" / "jobs"
        self.assertEqual(sorted(p.name for p in jobs.rglob("*.py")), ["gate_job.py", "jobkit.py", "slot_job.py"])
        self.assertEqual(images_mod.JOBS_DIR, PLUGIN / "scripts" / "omi_squad" / "entry" / "jobs")

    def test_browser_variant(self):
        self.assertEqual(images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0"),
                         "omi-agent-go-postgres:4d8ed38aa233")
        self.assertNotEqual(images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0"),
                            images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0", extra=("browser",)))
        text = images_mod.dockerfile([], extra=("browser",))
        self.assertIn("playwright", text.lower())
        self.assertLess(text.lower().index("playwright"), text.rindex("USER node"))
        self.assertNotIn("playwright", images_mod.dockerfile([]).lower())

    def test_browser_layer_installs_for_all_users(self):
        # Catches: the layer installing browsers as root into /root/.cache/ms-playwright, so the
        # container's `node` user (the agent) cannot launch them; or an unpinned/*latest playwright
        # whose browser build does not match @playwright/cli's bundled playwright-core.
        text = images_mod.dockerfile([], extra=("browser",))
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

    def test_browser_layer_names_the_installed_browser(self):
        # Catches: `playwright-cli open` asking for Google Chrome, which the image does not hold,
        # so it fails instead of opening the Chromium the image installs.
        self.assertIn("ENV PLAYWRIGHT_MCP_BROWSER=chromium",
                      images_mod.dockerfile([], extra=("browser",)))
        self.assertNotIn("PLAYWRIGHT_MCP_BROWSER", images_mod.dockerfile([]))

    def test_rebuild_removes_old_images_and_containers(self):
        # Catches: an image rebuild leaving the old multi-GB image behind, or pruning outside our label.
        h = self.sq.label
        fake = FakeDocker({("docker", "image", "inspect"): (1, ""), ("docker", "ps"): (0, f"omi-{h}-gate\n"),
                           ("docker", "image", "ls"): (0, "omi-agent-go-postgres:old111111111\n")})
        jobs = self.tmp / "jobs"
        jobs.mkdir()
        with mock.patch.object(docker_cli, "run", fake), mock.patch.object(images_mod, "JOBS_DIR", jobs), \
                mock.patch.object(images_mod, "content_digest", lambda p: self.STABLE_DIGEST):
            images_mod.ensure_image(self.sq)   # the old slot containers carry the label: they go (migration)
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
        self.assertNotIn(LAYER, images_mod.dockerfile(["go"]))
        self.assertEqual(images_mod.dockerfile(["go"]), images_mod.dockerfile(["go"], "claudecode"))
        text = images_mod.dockerfile(["go"], "other")
        self.assertIn(LAYER, text)
        self.assertLess(text.index(LAYER), text.rindex("USER node"))
        base = images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0")
        self.assertEqual(base, images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0", "claudecode"))
        self.assertRegex(images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0", "other"),
                         r"^omi-agent-go-postgres-other:[0-9a-f]{12}$")

    def test_opencode_image(self):
        # Catches: OpenCode's install missing from its image, or leaking into the Claude Code one.
        self.assertRegex(images_mod.image_name(self.sq, "0.5.0", "0.1.0", "0.1.0", "opencode").split(":")[0], r"-opencode$")
        text = images_mod.dockerfile(["go"], "opencode")
        self.assertIn("opencode-ai@${OPENCODE_VERSION}", text)
        self.assertIn("OPENCODE_VERSION=1.19.6", text)
        self.assertLess(text.index("OPENCODE_VERSION=1.19.6"), text.rindex("USER node"))
        self.assertNotIn("opencode", images_mod.dockerfile(["go"]))

    def test_build_context_packs_every_harness(self):
        other = other_harness(self)
        with self._fake_jobs():
            images_mod.build_context(self.sq, self.tmp / "ctx", "other")
        self.assertEqual(sorted(c.args[1] for c in other.pack_skills.call_args_list),
                         ["engineer", "quality-control-engineer", "reviewer"])
        self.assertIn(LAYER, (self.tmp / "ctx" / "Dockerfile").read_text(encoding="utf-8"))
        self.assertTrue((self.tmp / "ctx" / "omi" / "engineer" / "skills" / "execute").is_dir())   # claudecode's

    def test_rebuild_keeps_other_harness_image(self):
        # Catches: building one harness's image deleting the other harness's current image.
        other_harness(self)
        versions = self._same_tag(lambda: images_mod.versions(self.sq))
        base, mine = images_mod.image_name(self.sq, *versions), images_mod.image_name(self.sq, *versions, "other")
        stale = "omi-agent-go-postgres:old111111111"
        answers = {("docker", "image", "inspect", mine): (1, ""), ("docker", "ps"): (0, ""),
                   ("docker", "image", "ls"): (0, f"{base}\n{mine}\n{stale}\n")}
        fake = FakeDocker(answers)
        with mock.patch.object(docker_cli, "run", fake), self._fake_jobs(), \
                mock.patch.object(images_mod, "content_digest", lambda p: self.STABLE_DIGEST):
            self.assertEqual(images_mod.ensure_image(self.sq, "other"), mine)
        self.assertEqual(fake.named("rmi"), [["docker", "rmi", stale]])
        self.assertEqual(fake.named("build")[0][3], mine)

    def test_rebuild_keeps_browser_image_and_its_container(self):
        # Catches: a build while quality control runs (a harness layer built on first need, a
        # version bump) treating the browser-image container as stale: `docker rm -f` mid-run
        # and `docker rmi` of the browser image under it.
        versions = self._same_tag(lambda: images_mod.versions(self.sq))
        qc = images_mod.image_name(self.sq, *versions, "claudecode", ("browser",))
        oc = images_mod.image_name(self.sq, *versions, "opencode", ("browser",))
        stale = "omi-agent-go-postgres:old111111111"
        answers = {("docker", "image", "inspect"): (1, ""),
                   ("docker", "ps"): (0, f"omi-qc-ws-quality-control-engineer-1 {qc}\n"
                                        f"omi-qc2-ws-quality-control-engineer-2 {oc}\n"
                                        f"omi-old-ws-gate {stale}\n"),
                   ("docker", "image", "ls"): (0, f"{qc}\n{oc}\n{stale}\n")}
        fake = FakeDocker(answers)
        with mock.patch.object(docker_cli, "run", fake), self._fake_jobs(), \
                mock.patch.object(images_mod, "content_digest", lambda p: self.STABLE_DIGEST):
            images_mod.ensure_image(self.sq)   # building the base image while quality control runs
        self.assertEqual(fake.named("rm"), [["docker", "rm", "-f", "omi-old-ws-gate"]])
        self.assertEqual(fake.named("rmi"), [["docker", "rmi", stale]])

    def test_rebuild_keeps_docker_cli_image_and_its_container(self):
        # Catches: a concurrent engineer's build removing the quality control container that uses the host's Docker.
        versions = self._same_tag(lambda: images_mod.versions(self.sq))
        extra = ("browser", "docker-cli")
        qc = images_mod.image_name(self.sq, *versions, "claudecode", extra)
        oc = images_mod.image_name(self.sq, *versions, "opencode", extra)
        self.assertRegex(qc, r"^omi-agent-go-postgres-browser-docker-cli:")
        stale = "omi-agent-go-postgres-browser-docker-cli:old111111111"
        fake = FakeDocker({("docker", "image", "inspect"): (1, ""),
                           ("docker", "ps"): (0, f"omi-qc {qc}\nomi-qc2 {oc}\nomi-old {stale}\n"),
                           ("docker", "image", "ls"): (0, f"{qc}\n{oc}\n{stale}\n")})
        with mock.patch.object(docker_cli, "run", fake), self._fake_jobs(), \
                mock.patch.object(images_mod, "content_digest", lambda p: self.STABLE_DIGEST):
            images_mod.ensure_image(self.sq)
        self.assertEqual(fake.named("rm"), [["docker", "rm", "-f", "omi-old"]])
        self.assertEqual(fake.named("rmi"), [["docker", "rmi", stale]])

    def test_docker_client_only_in_its_layer(self):
        # Catches: the Docker client in an image of another role, or one from an image that can change under its tag.
        text = images_mod.dockerfile(["go"], extra=("browser", "docker-cli"))
        copies = [line for line in text.splitlines() if line.startswith("COPY --from=docker:")]
        self.assertEqual([line.split()[-1] for line in copies],
                         ["/usr/local/bin/docker", "/usr/local/libexec/docker/cli-plugins/docker-buildx",
                          "/usr/local/libexec/docker/cli-plugins/docker-compose"])
        for line in copies:
            self.assertRegex(line, r"--from=docker:[\d.]+-cli@sha256:[0-9a-f]{64} ")
            self.assertLess(text.index(line), text.rindex("USER node"))
        for extra in ((), ("browser",)):
            self.assertNotIn("--from=docker", images_mod.dockerfile(["go"], extra=extra))

    def test_base_image_enables_corepack_as_root(self):
        # Catches: an engineer container without the pinned pnpm (corepack off), or corepack asking
        # for a download prompt that stops a non-interactive run.
        text = images_mod.dockerfile([])
        self.assertIn("RUN corepack enable", text)
        self.assertIn("ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0", text)
        self.assertGreater(text.index("RUN corepack enable"), text.index("FROM node:"))
        self.assertLess(text.index("RUN corepack enable"), text.rindex("USER node"))
        self.assertLess(text.index("ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0"), text.rindex("USER node"))

    def test_waiting_command_skips_build_when_image_appears(self):
        # Catches: the late command rebuilding and removing the early one's containers.
        lock = self._lock()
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
        with mock.patch.object(docker_cli, "run", fake), mock.patch.object(images_mod.time, "sleep"):
            image = images_mod.ensure_image(self.sq)
        self.assertTrue(image.startswith("omi-agent-"))
        for verb in ("build", "rm", "rmi"):
            self.assertEqual(fake.named(verb), [])
        self.assertTrue(lock.exists())   # not ours: left alone

    def test_stale_lock_is_taken(self):
        lock = self._lock()
        lock.parent.mkdir(parents=True)
        lock.write_text("")
        old = lock.stat().st_mtime - 31 * 60
        os.utime(lock, (old, old))
        fake = FakeDocker({("docker", "image", "inspect"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake), self._fake_jobs(), mock.patch.object(images_mod.time, "sleep"):
            images_mod.ensure_image(self.sq)
        self.assertEqual(len(fake.named("build")), 1)
        self.assertFalse(lock.exists())

    def test_stale_takeover_loses_to_fresh_lock(self):
        # Catches: deleting a lock another command created after our mtime check, so two builds run.
        lock = self._lock()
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
        with mock.patch.object(docker_cli, "run", fake), self._fake_jobs(), \
                mock.patch.object(images_mod.time, "sleep", sleep), mock.patch.object(images_mod.os, "rename", rename):
            images_mod.ensure_image(self.sq)
        self.assertEqual(len(fake.named("build")), 1)
        self.assertEqual(list(lock.parent.glob("build.lock*")), [])

    def test_fresh_lock_put_back_never_overwrites_a_new_one(self):
        # Catches: a third command's lock, created while ours was moved aside, overwritten by the put-back (F-43).
        lock = self._lock()
        lock.parent.mkdir(parents=True)
        lock.write_text("first")   # fresh: take_stale gives it back
        real_link = os.link

        def link(src, dst):
            lock.write_text("third")   # a third command creates the lock in the gap
            return real_link(src, dst)
        with mock.patch.object(images_mod.os, "link", link):
            self.assertFalse(images_mod.take_stale(lock))
        self.assertEqual(lock.read_text(), "third")
        self.assertEqual(list(lock.parent.glob("build.lock.stale-*")), [])

    def test_lock_wait_limit(self):
        lock = self._lock()
        lock.parent.mkdir(parents=True)
        lock.write_text("")
        fake = FakeDocker({("docker", "image", "inspect"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake), mock.patch.object(images_mod.time, "sleep"), \
                mock.patch.object(images_mod, "LOCK_WAIT", 3):
            with self.assertRaises(InfraError) as ctx:
                images_mod.ensure_image(self.sq)
        self.assertIn("image build lock held", str(ctx.exception))

    def test_lock_released_when_build_fails(self):
        fake = FakeDocker({("docker", "image", "inspect"): (1, ""), ("docker", "build"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake), self._fake_jobs():
            with self.assertRaises(InfraError):
                images_mod.ensure_image(self.sq)
        self.assertFalse((self._lock()).exists())
        self.assertEqual(list(self._lock().parent.glob("build-*")), [])

    def test_build_folder_removed_after_build(self):
        fake = FakeDocker({("docker", "image", "inspect"): (1, "")})
        with mock.patch.object(docker_cli, "run", fake), self._fake_jobs():
            images_mod.ensure_image(self.sq)
        self.assertEqual(len(fake.named("build")), 1)
        self.assertEqual(list(self._lock().parent.glob("build-*")), [])
        self.assertFalse((self._lock()).exists())

if __name__ == "__main__":
    unittest.main()
