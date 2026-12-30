"""Docker containers: one container group per task, created, stopped, exec'd and inspected."""
import os
import subprocess
from collections.abc import Collection

from ..harness.registry import adapter
from ...domain.cpu_limit import cpu_limit
from ...domain.errors import InfraError
from ...domain.naming import label, container_name, group
from ...domain.paths import squad_dir
from ...domain.squad import Squad
from . import cli as docker_cli
from . import host_access
from . import images as images_mod
from . import volumes as volumes_mod

_CPUS: int | None = None


def _host_cpus() -> int:
    """The host's CPUs from Docker, read once per process."""
    global _CPUS
    if _CPUS is None:
        found = docker_cli.lines(docker_cli.run(["docker", "info", "--format", "{{.NCPU}}"]))
        if not (found and found[0].isdigit() and int(found[0]) > 0):
            raise InfraError("docker info: no CPU count")
        _CPUS = int(found[0])
    return _CPUS


class DockerContainers:
    """The workspace's containers (`sq` is its settings). Every docker call goes through `cli.run`."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def ensure_daemon(self) -> None:
        docker_cli.ensure_daemon()

    def _containers(self, all_: bool) -> list[str]:
        return docker_cli.containers(self.sq, all_)

    def _mounts(self) -> list[str]:
        hub, runs = squad_dir(self.sq) / "hub", squad_dir(self.sq) / "runs"
        hub.mkdir(parents=True, exist_ok=True)
        runs.mkdir(parents=True, exist_ok=True)
        return ["-v", f"{hub}:/hub", "-v", f"{runs}:/runs"]

    def _image(self, harness: str) -> str:
        """The harness's image; one with its own layer is built on first need (the base image is built up front)."""
        return images_mod.ensure_image(self.sq, harness) if images_mod.layer(harness) else \
            images_mod.image_name(self.sq, *images_mod.versions(self.sq), harness)

    def ensure(self, owner: str, display: str, *, home: str | None, work: bool, harness: str = "claudecode",
               extra: tuple[str, ...] = ()) -> str:
        """The container `display` of the owner's group, running: reused, restarted, or created. Returns its name.
        `home` ("eng", "rev" or None) mounts the harness's session volume; `work` mounts the owner's work volume at /ws.
        `extra` names image layers a container must carry (e.g. "browser"), built on first need; an existing
        container on a different image is removed and created from the layered image. The "docker-cli" layer comes
        with access to the host's Docker (`host_access`); no container without it gets any."""
        sq = self.sq
        grp = group(sq, owner)
        name = container_name(sq, owner, display)
        exists = name in self._containers(all_=True)
        if exists and extra:
            want = images_mod.image_name(sq, *images_mod.versions(sq), harness, extra)
            have = (docker_cli.lines(docker_cli.run(
                ["docker", "inspect", "--format", "{{.Config.Image}}", name])) or [""])[0]
            if want != have:
                docker_cli.run(["docker", "rm", "-f", name])
                exists = False
        if exists and name in self._containers(all_=False):
            return name
        if exists:
            docker_cli.run(["docker", "start", name])
            return name
        volumes = []
        if home:
            volumes.append((volumes_mod.create_home(sq, home, harness), adapter(harness).HOME))
        if work:
            volume = volumes_mod.work_volume(sq, owner)
            docker_cli.run(["docker", "volume", "create", "--label", label(sq), "--label", f"omi.task={owner}",
                            volume])
            volumes.append((volume, "/ws"))
        labels = [label(sq), f"omi.task={owner}", f"com.docker.compose.project={grp}",
                  f"com.docker.compose.service={display}"]
        limit = []
        if display == "gate":
            cpus = cpu_limit(_host_cpus(), sq.gate_slots, os.environ.get("OMI_GATE_CPUS"))
            limit = ["--cpus", str(cpus), "-e", f"OMI_CPUS={cpus}"]
        image = images_mod.ensure_image(sq, harness, extra) if extra else self._image(harness)
        access = host_access.run_args(sq, owner, image) if host_access.LAYER in extra else []
        docker_cli.run(["docker", "run", "-d", "--name", name, "--init",
                        *[x for entry in labels for x in ("--label", entry)],
                        *limit,
                        *self._mounts(), *[x for volume, mount in volumes for x in ("-v", f"{volume}:{mount}")],
                        *access, image, "sleep", "infinity"])
        return name

    def work_containers(self, owner: str) -> list[str]:
        """The owner's containers, running or not, that mount its work volume."""
        return docker_cli.lines(docker_cli.run(
            ["docker", "ps", "-a", "--filter", f"label={label(self.sq)}", "--filter", f"label=omi.task={owner}",
             "--filter", f"volume={volumes_mod.work_volume(self.sq, owner)}", "--format", "{{.Names}}"]))

    def start(self, name: str) -> None:
        docker_cli.run(["docker", "start", name])

    def stop(self, name: str) -> None:
        docker_cli.run(["docker", "stop", name], check=False)

    def stop_all(self, keep: Collection[str] = frozenset()) -> None:
        """Stop the running containers of the workspace, except those whose `omi.task` owner is in `keep`."""
        sq = self.sq
        rows = docker_cli.lines(docker_cli.run(
            ["docker", "ps", "--filter", f"label={label(sq)}", "--format", '{{.Names}} {{.Label "omi.task"}}']))
        names = [row.partition(" ")[0] for row in rows if row.partition(" ")[2] not in keep]
        if names:
            docker_cli.run(["docker", "stop", *names], check=False)

    def remove_group(self, owner: str) -> None:
        """The workspace's containers, plus removing an owner's whole group (its containers and volumes)."""
        volumes_mod.remove_group(self.sq, owner)

    def owners(self) -> set[str]:
        """Owners (`omi.task` labels) that still hold a container or a work volume in this workspace."""
        sq = self.sq
        found = set()
        for row in docker_cli.lines(docker_cli.run(
                ["docker", "ps", "-a", "--filter", f"label={label(sq)}",
                 "--format", '{{.Names}} {{.Label "omi.task"}}'])):
            found.add(row.partition(" ")[2])
        for row in docker_cli.lines(docker_cli.run(
                ["docker", "volume", "ls", "--filter", f"label={label(sq)}",
                 "--format", '{{.Name}} {{.Label "omi.task"}}'])):
            found.add(row.partition(" ")[2])
        return {owner for owner in found if owner}

    def on_home(self, home: str, argv: list[str], harness: str = "claudecode") -> None:
        """Run `argv` on a harness's session volume with no container up (e.g. delete a merged task's transcripts).
        Runs on the base image: a harness's own image is never built for this."""
        sq = self.sq
        docker_cli.run(["docker", "run", "--rm", "-u", "node", "-v",
                        f"{volumes_mod.create_home(sq, home, harness)}:{adapter(harness).HOME}",
                        images_mod.image_name(sq, *images_mod.versions(sq)), *argv])

    def exec_(self, name: str, argv: list[str], *, workdir: str = "/ws", timeout: int | None = None,
              check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """`env` goes in by name only (`-e NAME`): the values ride in the docker client's env, never in argv, and
        the container keeps nothing after the exec."""
        names = [x for key in (env or {}) for x in ("-e", key)]
        return docker_cli.run(["docker", "exec", *names, "-u", "node", "-w", workdir, name, *argv],
                              timeout=timeout, check=check, env={**os.environ, **env} if env else None)

    def write_file(self, name: str, path: str, text: str) -> None:
        docker_cli.run(["docker", "exec", "-i", "-u", "node", name, "sh", "-c",
                        'mkdir -p "$(dirname "$1")" && cat > "$1"', "_", path], input=text)

    def resources(self) -> dict:
        sq = self.sq
        images = docker_cli.lines(docker_cli.run(
            ["docker", "image", "ls", "-q", "--filter", f"label={label(sq)}"]))
        sizes = docker_cli.lines(docker_cli.run(
            ["docker", "image", "inspect", "--format", "{{.Size}}", *images])) if images else []
        return {"containers": len(self._containers(all_=True)),
                "volumes": len(docker_cli.lines(docker_cli.run(
                    ["docker", "volume", "ls", "-q", "--filter", f"label={label(sq)}"]))),
                "image_bytes": sum(int(s) for s in sizes)}
