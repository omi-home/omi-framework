"""Docker side of the squad: one image per stack set, one container group per task, cleanup by label only.

Every docker call goes through run(), so tests can replace it. Nothing here ever runs `docker system prune`.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .config import PLUGIN_DIR, ConfigError, InfraError, Squad, locate_plugin

DOCKER_DIR = PLUGIN_DIR / "docker"
JOBS_DIR = PLUGIN_DIR / "scripts" / "jobs"
STACK_LAYERS = ("go", "python", "dotnet")
NO_LAYER = ("react", "nextjs", "database", "plugin")   # node is in the base image; a database project needs only its engine
DATABASE_LAYERS = ("postgres",)
ROLE_SKILLS = {
    "engineer": ("execute", "lean", "debug", "backend", "database", "ui-design", "e2e", "commit"),
    "reviewer": ("review", "audit"),
}
DAEMON_DOWN = "Docker daemon không chạy: mở Docker Desktop rồi chạy lại"
HOME_MOUNT = "/home/node/.claude"


def run(argv: list[str], *, input: str | None = None, check: bool = True,
        timeout: int | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """`env` (full process env) only when a docker call must carry values it names with `-e NAME`."""
    try:
        result = subprocess.run(argv, input=input, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout, env=env)
    except FileNotFoundError:
        raise InfraError("docker not found: install Docker Desktop") from None
    except subprocess.TimeoutExpired:
        raise InfraError(f"docker {argv[1]} timed out after {timeout} s") from None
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


def dockerfile(stacks: list[str]) -> str:
    parts = [(DOCKER_DIR / "Dockerfile.base").read_text(encoding="utf-8")]
    parts += [(DOCKER_DIR / "stacks" / f"{s}.Dockerfile").read_text(encoding="utf-8") for s in stacks]
    return "\n".join(p.rstrip() + "\n" for p in parts) + "USER node\nWORKDIR /ws\n"


def _version(plugin: Path) -> str:
    return json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def versions(sq: Squad) -> tuple[str, str]:
    """(omi-skills version, omi-squad version): both go into the image tag."""
    return _version(locate_plugin("omi-skills", sq.root, "OMI_SKILLS_DIR")), _version(PLUGIN_DIR)


def image_name(sq: Squad, skills_version: str, squad_version: str) -> str:
    stacks = stacks_of(sq.apps)
    digest = hashlib.sha1((dockerfile(stacks) + skills_version + squad_version).encode("utf-8")).hexdigest()[:12]
    return f"omi-agent-{'-'.join(stacks) or 'base'}:{digest}"


def build_context(sq: Squad, dest: Path) -> Path:
    skills = locate_plugin("omi-skills", sq.root, "OMI_SKILLS_DIR")
    if dest.exists():
        shutil.rmtree(dest)
    ignore = shutil.ignore_patterns("__pycache__", "tests", ".git", "*.pyc")
    shutil.copytree(skills, dest / "omi" / "skills", ignore=ignore)
    for role, keep in ROLE_SKILLS.items():
        target = dest / "omi" / role
        shutil.copytree(skills, target, ignore=ignore)
        for skill in (target / "skills").iterdir():
            if skill.name not in keep:
                shutil.rmtree(skill)
    shutil.copytree(JOBS_DIR, dest / "omi" / "jobs", ignore=ignore)
    (dest / "Dockerfile").write_text(dockerfile(stacks_of(sq.apps)), encoding="utf-8", newline="\n")
    return dest


def slot_names(sq: Squad) -> list[str]:
    return [f"eng-{n}" for n in range(1, sq.max_parallel + 1)] + ["rev-1", "gate"]


def container(sq: Squad, slot: str) -> str:
    return f"omi-{sq.label}-{slot}"


def slot_container(sq: Squad, slot: str) -> str:
    """shortcut: bridge for callers still addressing slots; goes with the slot containers."""
    return container(sq, slot)


def _target(sq: Squad, name: str) -> str:
    """shortcut: a slot name from an unchanged caller still reaches its slot container; goes with the slots."""
    return container(sq, name) if name in slot_names(sq) else name


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def workspace_name(sq: Squad) -> str:
    return slug(sq.root.name)


def group(sq: Squad, owner: str) -> str:
    """Docker Desktop group of a task (`owner` is its key, or "release")."""
    return f"{slug(owner)}-{workspace_name(sq)}"


def display_name(profile: str, model: str, effort: str) -> str:
    return slug(f"{profile}-{model.removeprefix('claude-')}-{effort}")


def _home_volume(sq: Squad, home: str) -> str:
    return f"omi-{sq.label}-{home}-home"


def _create_home(sq: Squad, home: str) -> str:
    """Session volumes are shared by every task of the workspace, so they carry no task label."""
    volume = _home_volume(sq, home)
    run(["docker", "volume", "create", "--label", _label(sq), volume])
    return volume


def _work_volume(sq: Squad, owner: str) -> str:
    """By workspace label, not group: two workspaces with the same folder name never share one."""
    return f"omi-{sq.label}-{slug(owner)}-work"


def _label(sq: Squad) -> str:
    return f"omi.squad={sq.label}"


def _volume(sq: Squad, slot: str) -> str | None:
    if slot.startswith("eng-"):
        return f"omi-{sq.label}-eng-home"
    if slot.startswith("rev-"):
        return f"omi-{sq.label}-rev-home"
    return None


def squad_dir(sq: Squad) -> Path:
    return sq.root / ".omi" / "squad"


def _containers(sq: Squad, all_: bool) -> list[str]:
    return _lines(run(["docker", "ps", *(["-a"] if all_ else []), "--filter", f"label={_label(sq)}",
                       "--format", "{{.Names}}"]))


def ensure_image(sq: Squad) -> str:
    """Build the image if missing; a rebuild removes the workspace's containers and older images. Returns its name."""
    ensure_daemon()
    image = image_name(sq, *versions(sq))
    if run(["docker", "image", "inspect", image], check=False).returncode != 0:
        context = build_context(sq, squad_dir(sq) / "build")
        run(["docker", "build", "-t", image, "--label", _label(sq), str(context)])
        stale = _containers(sq, all_=True)
        if stale:
            run(["docker", "rm", "-f", *stale])   # they run the old image
        old = [i for i in _lines(run(["docker", "image", "ls", "--filter", f"label={_label(sq)}",
                                      "--format", "{{.Repository}}:{{.Tag}}"])) if i != image]
        if old:
            run(["docker", "rmi", *old])
        run(["docker", "builder", "prune", "-f", "--filter", f"label={_label(sq)}"])
    return image


def _mounts(sq: Squad) -> list[str]:
    hub, runs = squad_dir(sq) / "hub", squad_dir(sq) / "runs"
    hub.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    return ["-v", f"{hub}:/hub", "-v", f"{runs}:/runs"]


def ensure(sq: Squad, owner: str, display: str, *, home: str | None, work: bool) -> str:
    """The container `display` of the owner's group, running: reused, restarted, or created. Returns its name.
    `home` ("eng", "rev" or None) mounts that session volume; `work` mounts the owner's work volume at /ws."""
    grp = group(sq, owner)
    name = f"{grp}-{display}"
    if name in _containers(sq, all_=False):
        return name
    if name in _containers(sq, all_=True):
        run(["docker", "start", name])
        return name
    volumes = []
    if home:
        volumes.append((_create_home(sq, home), HOME_MOUNT))
    if work:
        volume = _work_volume(sq, owner)
        run(["docker", "volume", "create", "--label", _label(sq), "--label", f"omi.task={owner}", volume])
        volumes.append((volume, "/ws"))
    labels = [_label(sq), f"omi.task={owner}", f"com.docker.compose.project={grp}",
              f"com.docker.compose.service={display}"]
    run(["docker", "run", "-d", "--name", name, *[x for label in labels for x in ("--label", label)],
         *_mounts(sq), *[x for volume, mount in volumes for x in ("-v", f"{volume}:{mount}")],
         image_name(sq, *versions(sq)), "sleep", "infinity"])
    return name


def stop(sq: Squad, name: str) -> None:
    run(["docker", "stop", name], check=False)


def stop_all(sq: Squad) -> None:
    names = _containers(sq, all_=False)
    if names:
        run(["docker", "stop", *names], check=False)


def remove_group(sq: Squad, owner: str) -> None:
    """Remove the owner's containers and work volume; the shared session volumes stay."""
    names = _lines(run(["docker", "ps", "-a", "--filter", f"label={_label(sq)}", "--filter", f"label=omi.task={owner}",
                        "--format", "{{.Names}}"]))
    if names:
        run(["docker", "rm", "-f", *names])
    run(["docker", "volume", "rm", _work_volume(sq, owner)], check=False)


def on_home(sq: Squad, home: str, argv: list[str]) -> None:
    """Run `argv` on a session volume with no container up (e.g. delete a merged task's transcripts)."""
    run(["docker", "run", "--rm", "-u", "node", "-v", f"{_home_volume(sq, home)}:{HOME_MOUNT}",
         image_name(sq, *versions(sq)), *argv])


def up(sq: Squad) -> list[str]:
    """Build the image if missing, then start every slot that is not running. Returns the slots started."""
    image = ensure_image(sq)
    for name in {_volume(sq, s) for s in slot_names(sq)} - {None}:
        run(["docker", "volume", "create", "--label", _label(sq), name])
    hub, runs = squad_dir(sq) / "hub", squad_dir(sq) / "runs"
    hub.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    running = set(_containers(sq, all_=False))
    started = []
    for slot in slot_names(sq):
        name = container(sq, slot)
        if name in running:
            continue
        run(["docker", "rm", "-f", name], check=False)   # a stopped leftover with the same name
        volume = _volume(sq, slot)
        run(["docker", "run", "-d", "--name", name, "--label", _label(sq),
             "-v", f"{hub}:/hub", "-v", f"{runs}:/runs", *(["-v", f"{volume}:{HOME_MOUNT}"] if volume else []),
             image, "sleep", "infinity"])
        started.append(slot)
    return started


def down(sq: Squad, keep_volumes: bool = False) -> None:
    """Remove the slots; the session volumes too unless a task still waits on its session (blocked, findings)."""
    names = _containers(sq, all_=True)
    if names:
        run(["docker", "rm", "-f", *names])
    volumes = [] if keep_volumes else _lines(run(["docker", "volume", "ls", "-q", "--filter", f"label={_label(sq)}"]))
    if volumes:
        run(["docker", "volume", "rm", *volumes])
    for lock in (squad_dir(sq) / "slots").glob("*.lock"):
        lock.unlink(missing_ok=True)


def exec_(sq: Squad, name: str, argv: list[str], *, workdir: str = "/ws", timeout: int | None = None,
          check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """`env` goes in by name only (`-e NAME`): the values ride in the docker client's env, never in argv, and
    the container keeps nothing after the exec."""
    names = [x for name in (env or {}) for x in ("-e", name)]
    return run(["docker", "exec", *names, "-u", "node", "-w", workdir, _target(sq, name), *argv],
               timeout=timeout, check=check, env={**os.environ, **env} if env else None)


def write_file(sq: Squad, name: str, path: str, text: str) -> None:
    run(["docker", "exec", "-i", "-u", "node", _target(sq, name), "sh", "-c",
         'mkdir -p "$(dirname "$1")" && cat > "$1"', "_", path], input=text)


def resources(sq: Squad) -> dict:
    images = _lines(run(["docker", "image", "ls", "-q", "--filter", f"label={_label(sq)}"]))
    sizes = _lines(run(["docker", "image", "inspect", "--format", "{{.Size}}", *images])) if images else []
    return {"containers": len(_containers(sq, all_=True)),
            "volumes": len(_lines(run(["docker", "volume", "ls", "-q", "--filter", f"label={_label(sq)}"]))),
            "image_bytes": sum(int(s) for s in sizes)}


def clean(sq: Squad, all_: bool, keep_tasks: set[str] = frozenset(), *, keep_volumes: bool = False) -> list[str]:
    """Remove every workspace container. Volumes: all with `all_`; else the session volumes stay while a task waits
    (`keep_tasks`, the caller says which), and so do those tasks' work volumes.
    shortcut: `keep_volumes` (keep every volume) serves the unchanged CLI until it passes `keep_tasks`."""
    removed = []
    names = _containers(sq, all_=True)
    if names:
        run(["docker", "rm", "-f", *names])
        removed += [f"container {c}" for c in names]
    keep = set() if all_ else {_work_volume(sq, k) for k in keep_tasks}
    if keep_tasks and not all_:
        keep |= {_home_volume(sq, "eng"), _home_volume(sq, "rev")}
    volumes = [] if keep_volumes and not all_ else [
        v for v in _lines(run(["docker", "volume", "ls", "-q", "--filter", f"label={_label(sq)}"])) if v not in keep]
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
