"""Docker images: the workspace image, its build context and the build lock that serialises builds."""
import fnmatch
import functools
import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from ..harness.registry import ADAPTERS, adapter
from ..settings_file import PLUGIN_DIR, locate_plugin
from ...domain.errors import InfraError
from ...domain.naming import label
from ...domain.paths import squad_dir
from ...domain.squad import Squad
from ...domain.squad_core import squad_core
from ...domain.stacks import ROLE_SKILLS, stacks_of
from . import cli as docker_cli
from . import host_access

DOCKER_DIR = PLUGIN_DIR / "docker"
JOBS_DIR = PLUGIN_DIR / "scripts" / "omi_squad" / "entry" / "jobs"   # copied alone into the image at /opt/omi/jobs
SHARED_DIR = PLUGIN_DIR / "scripts" / "omi_squad" / "shared"
IGNORED = ("__pycache__", "tests", ".git", "*.pyc")   # what build_context leaves out of the image
LOCK_WAIT = 15 * 60    # seconds a command waits for another build before giving up
LOCK_STALE = 30 * 60   # a lock file older than this is abandoned


def layer(name: str | None) -> str:
    return adapter(name).IMAGE_LAYER if name else ""


def dockerfile(stacks: list[str], harness: str | None = None, extra: tuple[str, ...] = ()) -> str:
    """Base + stack layers, then the harness's own layer when it has one (only its image carries it)."""
    parts = [(DOCKER_DIR / "Dockerfile.base").read_text(encoding="utf-8")]
    parts += [(DOCKER_DIR / "stacks" / f"{s}.Dockerfile").read_text(encoding="utf-8") for s in stacks]
    parts += [layer(harness)] if layer(harness) else []
    parts += [(DOCKER_DIR / "stacks" / f"{layer}.Dockerfile").read_text(encoding="utf-8") for layer in extra]
    return "\n".join(p.rstrip() + "\n" for p in parts) + "USER node\nWORKDIR /ws\n"


def _version(plugin: Path) -> str:
    return json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def _ignored(path: Path, entry: Path) -> bool:
    return any(fnmatch.fnmatch(part, pattern)
               for part in path.relative_to(entry).parts for pattern in IGNORED)


@functools.lru_cache(maxsize=None)
def content_digest(paths: tuple[Path, ...]) -> str:
    """Sha1 hex over (path relative to its entry as posix, bytes) pairs sorted by path, skipping
    what build_context ignores. An entry is a file (hashed under its own name) or a folder. Cached
    per process: one command keeps one tag even when a file changes mid-run."""
    pairs: list[tuple[bytes, bytes]] = []
    for entry in paths:
        if entry.is_dir():
            pairs += [(path.relative_to(entry).as_posix().encode("utf-8"), path.read_bytes())
                      for path in sorted(entry.rglob("*"))
                      if path.is_file() and not _ignored(path, entry)]
        elif entry.is_file():
            pairs.append((entry.name.encode("utf-8"), entry.read_bytes()))
    return hashlib.sha1(b"".join(name + b"\0" + str(len(data)).encode("ascii") + b"\0" + data
                                   for name, data in sorted(pairs))).hexdigest()


def versions(sq: Squad) -> tuple[str, str, str]:
    """(omi-skills version, omi-squad version, omi-lint version): all three go into the image tag, each
    with a digest of the content it names -- the skills folder, what shapes the build context on this
    side, and the omi-lint folder.
    shortcut: editing a source checkout during a run gives a second command another tag, and its
    rebuild removes the first run's containers; upgrade when a squad is run from a checkout that
    is being edited."""
    skills = locate_plugin("omi-skills", sq.root, "OMI_SKILLS_DIR")
    lint = locate_plugin("omi-lint", sq.root, "OMI_LINT_DIR")
    squad_paths = (JOBS_DIR, SHARED_DIR / "domain" / "stacks.py", SHARED_DIR / "domain" / "squad_core.py",
                   SHARED_DIR / "adapters" / "harness")
    return (f"{_version(skills)}+{content_digest((skills,))}",
            f"{_version(PLUGIN_DIR)}+{content_digest(squad_paths)}",
            f"{_version(lint)}+{content_digest((lint,))}")


def image_name(sq: Squad, skills_version: str, squad_version: str, lint_version: str,
               harness: str | None = None, extra: tuple[str, ...] = ()) -> str:
    """A harness with its own layer gets its own repository (`-<harness>`); the others share the base image."""
    stacks = stacks_of(sq.apps)
    text = dockerfile(stacks, harness, extra)
    digest = hashlib.sha1((text + skills_version + squad_version + lint_version).encode("utf-8")).hexdigest()[:12]
    suffix = f"{'-' + harness if layer(harness) else ''}{'-' + '-'.join(extra) if extra else ''}"
    return f"omi-agent-{'-'.join(stacks) or 'base'}{suffix}:{digest}"


def build_context(sq: Squad, dest: Path, harness: str | None = None, extra: tuple[str, ...] = ()) -> Path:
    """Skills, omi-lint beside them at `omi/omi-lint`, each role's skills laid out by every registered
    harness, jobs, and the harness's Dockerfile."""
    skills = locate_plugin("omi-skills", sq.root, "OMI_SKILLS_DIR")
    lint = locate_plugin("omi-lint", sq.root, "OMI_LINT_DIR")
    if dest.exists():
        shutil.rmtree(dest)
    ignore = shutil.ignore_patterns(*IGNORED)
    shutil.copytree(skills, dest / "omi" / "skills", ignore=ignore)
    shutil.copytree(lint, dest / "omi" / "omi-lint", ignore=ignore)
    with tempfile.TemporaryDirectory() as tmp:
        for role, keep in ROLE_SKILLS.items():
            role_dir = Path(tmp) / role
            shutil.copytree(skills, role_dir, ignore=ignore)
            # The role's own core.md copy gets the squad's verify rule; omi/skills stays as the source has it.
            core_path = role_dir / "core" / "core.md"
            core_path.write_text(squad_core(core_path.read_text(encoding="utf-8"), role),
                                 encoding="utf-8", newline="\n")
            for skill in (role_dir / "skills").iterdir():
                if skill.name not in keep:
                    shutil.rmtree(skill)
            for h in ADAPTERS.values():
                h.pack_skills(role_dir, role, dest)
    shutil.copytree(JOBS_DIR, dest / "omi" / "jobs", ignore=ignore)
    (dest / "Dockerfile").write_text(dockerfile(stacks_of(sq.apps), harness, extra), encoding="utf-8", newline="\n")
    return dest


def _image_present(image: str) -> bool:
    return docker_cli.run(["docker", "image", "inspect", image], check=False).returncode == 0


def take_stale(lock: Path) -> bool:
    """Remove a stale lock atomically: rename it away first, so only one command takes it over.
    True when it was removed or already gone; False when it turned out to be fresh (put back)."""
    mine = lock.with_name(f"{lock.name}.stale-{os.getpid()}")
    try:
        os.rename(lock, mine)
    except FileNotFoundError:
        return True   # another command took it
    if time.time() - mine.stat().st_mtime > LOCK_STALE:
        mine.unlink(missing_ok=True)
        return True
    try:
        os.link(mine, lock)   # a fresh lock created after our mtime check: give it back, never over a new one
    except OSError:
        pass
    mine.unlink(missing_ok=True)
    return False


def _take_lock(lock: Path, image: str) -> bool:
    """Create the lock file, waiting for another build. False when the image appeared while waiting."""
    lock.parent.mkdir(parents=True, exist_ok=True)
    waited = 0
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            pass
        try:
            # shortcut: mtime-based stale lock, upgrade to pid check if builds ever take longer
            if time.time() - lock.stat().st_mtime > LOCK_STALE:
                if take_stale(lock):
                    continue
        except FileNotFoundError:
            continue   # released between our attempt and the stat
        if waited >= LOCK_WAIT:
            raise InfraError(f"image build lock held: {lock}; remove it if no squad command is running")
        time.sleep(1)
        waited += 1
        if _image_present(image):
            return False


def ensure_image(sq: Squad, harness: str | None = None, extra: tuple[str, ...] = ()) -> str:
    """Build the harness's image if missing; a rebuild removes the workspace's containers on other images and older
    images (every harness's current image stays, quality control's variants included). Returns its name.
    A lock file serialises builds: a command that waited finds the image built and does nothing more."""
    docker_cli.ensure_daemon()
    image = image_name(sq, *versions(sq), harness, extra)
    if _image_present(image):
        return image
    lock = squad_dir(sq) / "build.lock"
    if not _take_lock(lock, image):
        return image
    context = squad_dir(sq) / f"build-{image.rsplit(':', 1)[-1]}"
    try:
        if _image_present(image):   # another command finished between our check and the lock
            return image
        build_context(sq, context, harness, extra)
        docker_cli.run(["docker", "build", "-t", image, "--label", label(sq), str(context)])
        current = {image_name(sq, *versions(sq), h, layers) for h in (None, *ADAPTERS)
                   for layers in ((), ("browser",), ("browser", host_access.LAYER))}
        current.add(image)
        listed = [c.split() for c in docker_cli.lines(docker_cli.run(
            ["docker", "ps", "-a", "--filter", f"label={label(sq)}", "--format", "{{.Names}} {{.Image}}"]))]
        stale = [c[0] for c in listed if (c[1:] or [""])[0] not in current]   # another harness's runs go on
        if stale:
            docker_cli.run(["docker", "rm", "-f", *stale])   # they run an old image
        old = [i for i in docker_cli.lines(docker_cli.run(
            ["docker", "image", "ls", "--filter", f"label={label(sq)}",
             "--format", "{{.Repository}}:{{.Tag}}"])) if i not in current]
        if old:
            docker_cli.run(["docker", "rmi", *old])
        docker_cli.run(["docker", "builder", "prune", "-f", "--filter", f"label={label(sq)}"])
    finally:
        shutil.rmtree(context, ignore_errors=True)
        shutil.rmtree(squad_dir(sq) / "build", ignore_errors=True)   # pre-digest folder of older versions
        lock.unlink(missing_ok=True)
    return image
