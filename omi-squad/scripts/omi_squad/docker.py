"""Docker side of the squad: one image per stack set, one container group per task, cleanup by label only.

Every docker call goes through run(), so tests can replace it. Nothing here ever runs `docker system prune`.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Collection
from pathlib import Path

from .shared.adapters.harness.registry import ADAPTERS, adapter
from .shared.adapters.settings_file import PLUGIN_DIR, locate_plugin
from .shared.domain.errors import ConfigError, InfraError
from .shared.domain.squad import Squad

DOCKER_DIR = PLUGIN_DIR / "docker"
JOBS_DIR = PLUGIN_DIR / "scripts" / "jobs"
STACK_LAYERS = ("go", "python", "dotnet")
NO_LAYER = ("react", "nextjs", "database", "plugin")   # node is in the base image; a database project needs only its engine
DATABASE_LAYERS = ("postgres",)
ROLE_SKILLS = {
    "engineer": ("execute", "lean", "debug", "backend", "database", "ui-design", "e2e", "commit"),
    "reviewer": ("review", "audit"),
    "quality-control-engineer": ("quality-control", "e2e"),
}
DAEMON_DOWN = "Docker daemon không chạy: mở Docker Desktop rồi chạy lại"
LOCK_WAIT = 15 * 60    # seconds a command waits for another build before giving up
LOCK_STALE = 30 * 60   # a lock file older than this is abandoned


class DockerTimeout(InfraError):
    """A docker call that ran past its timeout: an InfraError like any other, told apart so a hung harness
    run stops as `stalled` instead of `infra`. Carries the partial stdout/stderr the call produced by then
    (TimeoutExpired's output/stderr, decoded), so the caller can keep the stalled run's last output."""

    def __init__(self, message: str, *, stdout: str = "", stderr: str = ""):
        super().__init__(message)
        self.stdout, self.stderr = stdout, stderr


def run(argv: list[str], *, input: str | None = None, check: bool = True,
        timeout: int | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """`env` (full process env) only when a docker call must carry values it names with `-e NAME`."""
    try:
        result = subprocess.run(argv, input=input, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout, env=env)
    except FileNotFoundError:
        raise InfraError("docker not found: install Docker Desktop") from None
    except subprocess.TimeoutExpired as expired:
        # TimeoutExpired carries bytes even with text=True (older Pythons: output as bytes, stdout None).
        decode = lambda part: part.decode("utf-8", "replace") if isinstance(part, bytes) else (part or "")
        raise DockerTimeout(f"docker {argv[1]} timed out after {timeout} s",
                            stdout=decode(expired.output), stderr=decode(expired.stderr)) from None
    if check and result.returncode != 0:
        last = (result.stderr.strip().splitlines() or [f"exit {result.returncode}"])[-1]
        raise InfraError(f"docker {argv[1]}: {last}")
    return result


def _lines(result: subprocess.CompletedProcess) -> list[str]:
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def ensure_daemon() -> None:
    try:
        down = run(["docker", "info"], check=False).returncode != 0
    except InfraError:
        down = True
    if down:
        raise InfraError(DAEMON_DOWN)


def stacks_of(apps: list[dict]) -> list[str]:
    stacks = set()
    for i, app in enumerate(apps):
        stack = app.get("stack")
        if stack in STACK_LAYERS:
            stacks.add(stack)
        elif stack not in NO_LAYER:
            raise ConfigError(f".omi/omi-setting.json: skills.apps[{i}].stack '{stack}' has no squad image layer")
        if app.get("database") in DATABASE_LAYERS:
            stacks.add(app["database"])
    return sorted(stacks)


def _layer(name: str | None) -> str:
    return adapter(name).IMAGE_LAYER if name else ""


def dockerfile(stacks: list[str], harness: str | None = None, extra: tuple[str, ...] = ()) -> str:
    """Base + stack layers, then the harness's own layer when it has one (only its image carries it)."""
    parts = [(DOCKER_DIR / "Dockerfile.base").read_text(encoding="utf-8")]
    parts += [(DOCKER_DIR / "stacks" / f"{s}.Dockerfile").read_text(encoding="utf-8") for s in stacks]
    parts += [_layer(harness)] if _layer(harness) else []
    parts += [(DOCKER_DIR / "stacks" / f"{layer}.Dockerfile").read_text(encoding="utf-8") for layer in extra]
    return "\n".join(p.rstrip() + "\n" for p in parts) + "USER node\nWORKDIR /ws\n"


def _version(plugin: Path) -> str:
    return json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def versions(sq: Squad) -> tuple[str, str]:
    """(omi-skills version, omi-squad version): both go into the image tag."""
    return _version(locate_plugin("omi-skills", sq.root, "OMI_SKILLS_DIR")), _version(PLUGIN_DIR)


def image_name(sq: Squad, skills_version: str, squad_version: str, harness: str | None = None,
               extra: tuple[str, ...] = ()) -> str:
    """A harness with its own layer gets its own repository (`-<harness>`); the others share the base image."""
    stacks = stacks_of(sq.apps)
    text = dockerfile(stacks, harness, extra)
    digest = hashlib.sha1((text + skills_version + squad_version).encode("utf-8")).hexdigest()[:12]
    suffix = f"{'-' + harness if _layer(harness) else ''}{'-' + '-'.join(extra) if extra else ''}"
    return f"omi-agent-{'-'.join(stacks) or 'base'}{suffix}:{digest}"


def build_context(sq: Squad, dest: Path, harness: str | None = None, extra: tuple[str, ...] = ()) -> Path:
    """Skills, each role's skills laid out by every registered harness, jobs, and the harness's Dockerfile."""
    skills = locate_plugin("omi-skills", sq.root, "OMI_SKILLS_DIR")
    if dest.exists():
        shutil.rmtree(dest)
    ignore = shutil.ignore_patterns("__pycache__", "tests", ".git", "*.pyc")
    shutil.copytree(skills, dest / "omi" / "skills", ignore=ignore)
    with tempfile.TemporaryDirectory() as tmp:
        for role, keep in ROLE_SKILLS.items():
            role_dir = Path(tmp) / role
            shutil.copytree(skills, role_dir, ignore=ignore)
            for skill in (role_dir / "skills").iterdir():
                if skill.name not in keep:
                    shutil.rmtree(skill)
            for h in ADAPTERS.values():
                h.pack_skills(role_dir, role, dest)
    shutil.copytree(JOBS_DIR, dest / "omi" / "jobs", ignore=ignore)
    (dest / "Dockerfile").write_text(dockerfile(stacks_of(sq.apps), harness, extra), encoding="utf-8", newline="\n")
    return dest


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def workspace_name(sq: Squad) -> str:
    return slug(sq.root.name)


def group(sq: Squad, owner: str) -> str:
    """Docker Desktop group of a task (`owner` is its key, or "release")."""
    return f"{slug(owner)}-{workspace_name(sq)}"


def display_name(profile: str, model: str, effort: str, harness: str = "claudecode") -> str:
    """Claude Code keeps the old names; another harness's containers carry it last, so a moved profile gets a new one."""
    who = f"{profile}-{model.removeprefix('claude-')}-{effort}"
    return slug(who if harness == "claudecode" else f"{who}-{harness}")


def _home_volume(sq: Squad, home: str, harness: str = "claudecode") -> str:
    """Claude Code keeps its volume names from before other harnesses existed."""
    return f"omi-{sq.label}-{home}-home" if harness == "claudecode" else f"omi-{sq.label}-{harness}-{home}-home"


def _create_home(sq: Squad, home: str, harness: str = "claudecode") -> str:
    """Session volumes are shared by every task of the workspace, so they carry no task label."""
    volume = _home_volume(sq, home, harness)
    run(["docker", "volume", "create", "--label", _label(sq), volume])
    return volume


def _work_volume(sq: Squad, owner: str) -> str:
    """By workspace label, not group: two workspaces with the same folder name never share one."""
    return f"omi-{sq.label}-{slug(owner)}-work"


def _label(sq: Squad) -> str:
    return f"omi.squad={sq.label}"


def squad_dir(sq: Squad) -> Path:
    return sq.root / ".omi" / "squad"


def _containers(sq: Squad, all_: bool) -> list[str]:
    return _lines(run(["docker", "ps", *(["-a"] if all_ else []), "--filter", f"label={_label(sq)}",
                       "--format", "{{.Names}}"]))


def _image_present(image: str) -> bool:
    return run(["docker", "image", "inspect", image], check=False).returncode == 0


def _take_stale(lock: Path) -> bool:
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
                if _take_stale(lock):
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
    images (every harness's current image stays, browser variant included). Returns its name.
    A lock file serialises builds: a command that waited finds the image built and does nothing more."""
    ensure_daemon()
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
        run(["docker", "build", "-t", image, "--label", _label(sq), str(context)])
        current = {image_name(sq, *versions(sq), h) for h in (None, *ADAPTERS)}
        current |= {image_name(sq, *versions(sq), h, ("browser",)) for h in (None, *ADAPTERS)}
        current.add(image)
        listed = [c.split() for c in _lines(run(["docker", "ps", "-a", "--filter", f"label={_label(sq)}",
                                                 "--format", "{{.Names}} {{.Image}}"]))]
        stale = [c[0] for c in listed if (c[1:] or [""])[0] not in current]   # another harness's runs go on
        if stale:
            run(["docker", "rm", "-f", *stale])   # they run an old image
        old = [i for i in _lines(run(["docker", "image", "ls", "--filter", f"label={_label(sq)}",
                                      "--format", "{{.Repository}}:{{.Tag}}"])) if i not in current]
        if old:
            run(["docker", "rmi", *old])
        run(["docker", "builder", "prune", "-f", "--filter", f"label={_label(sq)}"])
    finally:
        shutil.rmtree(context, ignore_errors=True)
        shutil.rmtree(squad_dir(sq) / "build", ignore_errors=True)   # pre-digest folder of older versions
        lock.unlink(missing_ok=True)
    return image


def _mounts(sq: Squad) -> list[str]:
    hub, runs = squad_dir(sq) / "hub", squad_dir(sq) / "runs"
    hub.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    return ["-v", f"{hub}:/hub", "-v", f"{runs}:/runs"]


def container_name(sq: Squad, owner: str, display: str) -> str:
    """Name of the owner's container `display`; the workspace label keeps same-named folders apart."""
    return f"{group(sq, owner)}-{display}-{sq.label[:6]}"


def _image(sq: Squad, harness: str) -> str:
    """The harness's image; one with its own layer is built on first need (the base image is built up front)."""
    return ensure_image(sq, harness) if _layer(harness) else image_name(sq, *versions(sq), harness)


def ensure(sq: Squad, owner: str, display: str, *, home: str | None, work: bool, harness: str = "claudecode",
           extra: tuple[str, ...] = ()) -> str:
    """The container `display` of the owner's group, running: reused, restarted, or created. Returns its name.
    `home` ("eng", "rev" or None) mounts the harness's session volume; `work` mounts the owner's work volume at /ws.
    `extra` names image layers a new container must carry (e.g. "browser"), built on first need."""
    grp = group(sq, owner)
    name = container_name(sq, owner, display)
    if name in _containers(sq, all_=False):
        return name
    if name in _containers(sq, all_=True):
        run(["docker", "start", name])
        return name
    volumes = []
    if home:
        volumes.append((_create_home(sq, home, harness), adapter(harness).HOME))
    if work:
        volume = _work_volume(sq, owner)
        run(["docker", "volume", "create", "--label", _label(sq), "--label", f"omi.task={owner}", volume])
        volumes.append((volume, "/ws"))
    labels = [_label(sq), f"omi.task={owner}", f"com.docker.compose.project={grp}",
              f"com.docker.compose.service={display}"]
    run(["docker", "run", "-d", "--name", name, "--init", *[x for label in labels for x in ("--label", label)],
         *_mounts(sq), *[x for volume, mount in volumes for x in ("-v", f"{volume}:{mount}")],
         ensure_image(sq, harness, extra) if extra else _image(sq, harness), "sleep", "infinity"])
    return name


def stop(sq: Squad, name: str) -> None:
    run(["docker", "stop", name], check=False)


def stop_all(sq: Squad, keep: Collection[str] = frozenset()) -> None:
    """Stop the running containers of the workspace, except those whose `omi.task` owner is in `keep`."""
    rows = _lines(run(["docker", "ps", "--filter", f"label={_label(sq)}",
                       "--format", '{{.Names}} {{.Label "omi.task"}}']))
    names = [row.partition(" ")[0] for row in rows if row.partition(" ")[2] not in keep]
    if names:
        run(["docker", "stop", *names], check=False)


def owners(sq: Squad) -> set[str]:
    """Owners (`omi.task` labels) that still hold a container or a work volume in this workspace."""
    found = set()
    for row in _lines(run(["docker", "ps", "-a", "--filter", f"label={_label(sq)}",
                           "--format", '{{.Names}} {{.Label "omi.task"}}'])):
        found.add(row.partition(" ")[2])
    for row in _lines(run(["docker", "volume", "ls", "--filter", f"label={_label(sq)}",
                           "--format", '{{.Name}} {{.Label "omi.task"}}'])):
        found.add(row.partition(" ")[2])
    return {owner for owner in found if owner}


def remove_group(sq: Squad, owner: str) -> None:
    """Remove the owner's containers and work volume; the shared session volumes stay."""
    names = _lines(run(["docker", "ps", "-a", "--filter", f"label={_label(sq)}", "--filter", f"label=omi.task={owner}",
                        "--format", "{{.Names}}"]))
    if names:
        run(["docker", "rm", "-f", *names])
    run(["docker", "volume", "rm", _work_volume(sq, owner)], check=False)


def on_home(sq: Squad, home: str, argv: list[str], harness: str = "claudecode") -> None:
    """Run `argv` on a harness's session volume with no container up (e.g. delete a merged task's transcripts).
    Runs on the base image: a harness's own image is never built for this."""
    run(["docker", "run", "--rm", "-u", "node", "-v", f"{_create_home(sq, home, harness)}:{adapter(harness).HOME}",
         image_name(sq, *versions(sq)), *argv])


def exec_(sq: Squad, name: str, argv: list[str], *, workdir: str = "/ws", timeout: int | None = None,
          check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """`env` goes in by name only (`-e NAME`): the values ride in the docker client's env, never in argv, and
    the container keeps nothing after the exec."""
    names = [x for key in (env or {}) for x in ("-e", key)]
    return run(["docker", "exec", *names, "-u", "node", "-w", workdir, name, *argv],
               timeout=timeout, check=check, env={**os.environ, **env} if env else None)


def write_file(sq: Squad, name: str, path: str, text: str) -> None:
    run(["docker", "exec", "-i", "-u", "node", name, "sh", "-c",
         'mkdir -p "$(dirname "$1")" && cat > "$1"', "_", path], input=text)


def resources(sq: Squad) -> dict:
    images = _lines(run(["docker", "image", "ls", "-q", "--filter", f"label={_label(sq)}"]))
    sizes = _lines(run(["docker", "image", "inspect", "--format", "{{.Size}}", *images])) if images else []
    return {"containers": len(_containers(sq, all_=True)),
            "volumes": len(_lines(run(["docker", "volume", "ls", "-q", "--filter", f"label={_label(sq)}"]))),
            "image_bytes": sum(int(s) for s in sizes)}


def clean(sq: Squad, all_: bool, keep_tasks: set[str] = frozenset()) -> list[str]:
    """Remove every workspace container. Volumes: all with `all_`; else the session volumes stay while a task waits
    (`keep_tasks`, the caller says which), and so do those tasks' work volumes."""
    removed = []
    names = _containers(sq, all_=True)
    if names:
        run(["docker", "rm", "-f", *names])
        removed += [f"container {c}" for c in names]
    keep = set() if all_ else {_work_volume(sq, k) for k in keep_tasks}
    if keep_tasks and not all_:
        keep |= {_home_volume(sq, home, h) for h in ADAPTERS for home in ("eng", "rev")}
    volumes = [v for v in _lines(run(["docker", "volume", "ls", "-q", "--filter", f"label={_label(sq)}"]))
               if v not in keep]
    if volumes:
        run(["docker", "volume", "rm", *volumes])
        removed += [f"volume {v}" for v in volumes]
    for lock in (squad_dir(sq) / "slots").glob("*.lock"):
        lock.unlink(missing_ok=True)
    if all_:
        images = _lines(run(["docker", "image", "ls", "--filter", f"label={_label(sq)}",
                             "--format", "{{.Repository}}:{{.Tag}}"]))
        if images:
            run(["docker", "rmi", *images])
        run(["docker", "builder", "prune", "-f", "--filter", f"label={_label(sq)}"])
        removed += [f"image {i}" for i in images] + ["build cache"]
    return removed
