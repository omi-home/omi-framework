"""Docker volumes: the shared session volumes and each task's work volume, removed by group or on clean."""
from ..harness.registry import ADAPTERS
from ...domain.naming import label, slug
from ...domain.paths import squad_dir
from ...domain.squad import Squad
from . import cli as docker_cli


def home_volume(sq: Squad, home: str, harness: str = "claudecode") -> str:
    """Claude Code keeps its volume names from before other harnesses existed."""
    return f"omi-{sq.label}-{home}-home" if harness == "claudecode" else f"omi-{sq.label}-{harness}-{home}-home"


def create_home(sq: Squad, home: str, harness: str = "claudecode") -> str:
    """Session volumes are shared by every task of the workspace, so they carry no task label."""
    volume = home_volume(sq, home, harness)
    docker_cli.run(["docker", "volume", "create", "--label", label(sq), volume])
    return volume


def work_volume(sq: Squad, owner: str) -> str:
    """By workspace label, not group: two workspaces with the same folder name never share one."""
    return f"omi-{sq.label}-{slug(owner)}-work"


def remove_group(sq: Squad, owner: str) -> None:
    """Remove the owner's containers and work volume; the shared session volumes stay."""
    names = docker_cli.lines(docker_cli.run(
        ["docker", "ps", "-a", "--filter", f"label={label(sq)}", "--filter", f"label=omi.task={owner}",
         "--format", "{{.Names}}"]))
    if names:
        docker_cli.run(["docker", "rm", "-f", *names])
    docker_cli.run(["docker", "volume", "rm", work_volume(sq, owner)], check=False)


def clean(sq: Squad, all_: bool, keep_tasks: set[str] = frozenset()) -> list[str]:
    """Remove every workspace container. Volumes: all with `all_`; else the session volumes stay while a task waits
    (`keep_tasks`, the caller says which), and so do those tasks' work volumes."""
    removed = []
    names = docker_cli.containers(sq, all_=True)
    if names:
        docker_cli.run(["docker", "rm", "-f", *names])
        removed += [f"container {c}" for c in names]
    keep = set() if all_ else {work_volume(sq, k) for k in keep_tasks}
    if keep_tasks and not all_:
        keep |= {home_volume(sq, home, h) for h in ADAPTERS for home in ("eng", "rev")}
    volumes = [v for v in docker_cli.lines(docker_cli.run(
        ["docker", "volume", "ls", "-q", "--filter", f"label={label(sq)}"])) if v not in keep]
    if volumes:
        docker_cli.run(["docker", "volume", "rm", *volumes])
        removed += [f"volume {v}" for v in volumes]
    for lock in (squad_dir(sq) / "slots").glob("*.lock"):
        lock.unlink(missing_ok=True)
    if all_:
        images = docker_cli.lines(docker_cli.run(
            ["docker", "image", "ls", "--filter", f"label={label(sq)}", "--format", "{{.Repository}}:{{.Tag}}"]))
        if images:
            docker_cli.run(["docker", "rmi", *images])
        docker_cli.run(["docker", "builder", "prune", "-f", "--filter", f"label={label(sq)}"])
        removed += [f"image {i}" for i in images] + ["build cache"]
    return removed
