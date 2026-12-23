"""The host's Docker around a quality control run: lists what is there, and removes what the run's throwaway
workspaces made. Implements the quality HostDocker port."""
import os
import shutil
from pathlib import Path

from ..domain.docker_changes import Resource
from ...shared.adapters.docker import cli as docker_cli
from ...shared.adapters.docker.host_access import docker_path
from ...shared.domain.errors import InfraError
from ...shared.domain.paths import qc_work_dir
from ...shared.domain.squad import Squad, label_of

# kind -> (list command, `--format` of id and name, remove command), in the order they can be removed.
# `rm -v` takes a container's anonymous volumes along, never a named one.
KINDS = {"container": (["docker", "ps", "-a"], "{{.ID}} {{.Names}}", ["docker", "rm", "-f", "-v"]),
         "volume": (["docker", "volume", "ls"], "{{.Name}} {{.Name}}", ["docker", "volume", "rm"]),
         "image": (["docker", "image", "ls"], "{{.ID}} {{.Repository}}:{{.Tag}}", ["docker", "rmi"])}
SQUAD_LABEL = ' {{.Label "omi.squad"}}'


def _listed(kind: str, squad: str | None = None) -> list[tuple[str, str, str]]:
    """(id, name, squad label) of every resource of the kind, or only of those labelled `omi.squad=<squad>`.
    An unnamed one goes by its id; an image never shows its label."""
    command, shown, _ = KINDS[kind]
    only = ["--filter", f"label=omi.squad={squad}"] if squad else []
    rows = []
    for line in docker_cli.lines(docker_cli.run(
            [*command, *only, "--format", shown + ("" if kind == "image" else SQUAD_LABEL)])):
        id_, name, owner = [*line.split(" "), "", ""][:3]
        rows.append((id_, id_ if name in ("", "<none>:<none>") else name, owner))
    return rows


def _remove_tree(folder: Path) -> None:
    """Remove the folder, read-only entries included. Links are removed, never followed."""
    for parent, dirs, files in os.walk(folder):
        for path in (os.path.join(parent, name) for name in (*dirs, *files)):
            if not os.path.islink(path):
                try:
                    os.chmod(path, 0o700)
                except OSError:
                    pass   # somebody else's file: rmtree says so if it matters
    shutil.rmtree(folder)


class HostDocker:
    """`sq` is the workspace's settings. Every docker call goes through `cli.run`."""

    def __init__(self, sq: Squad):
        self.sq = sq
        self._labels: dict[str, set[str]] = {}   # run key -> the workspace labels its cleans have seen

    def snapshot(self) -> dict[str, dict[str, Resource]]:
        """Every container (running or not), volume and image of the host: kind -> id -> resource. Without what
        carries a label of the run's throwaway workspaces: `clean` removes that and names what stays."""
        scratch = set().union(*self._labels.values())
        found = {kind: {id_: Resource(name, owner == self.sq.label)
                        for id_, name, owner in _listed(kind) if owner not in scratch}
                 for kind in ("container", "volume")}
        images = _listed("image")
        mine = {id_ for id_, _, _ in _listed("image", self.sq.label)}
        left_out = {id_ for label in sorted(scratch) for id_, _, _ in _listed("image", label)}
        return {**found, "image": {id_: Resource(name, id_ in mine)
                                   for id_, name, _ in images if id_ not in left_out}}

    def clean(self, key: str) -> list[str]:
        """Remove what the throwaway workspaces of the run's scratch folder made, known by their labels, then the
        folder. Returns a line for each thing that stayed. A second call tries again what stayed the first time,
        its folder gone or not. A failed listing raises and keeps the folder: a later run finds the labels by it."""
        scratch = Path(qc_work_dir(self.sq, key))
        labels = self._labels.setdefault(key, set())
        labels.update(label_of(docker_path(Path(parent)))
                      for parent, dirs, _ in os.walk(scratch) if ".omi" in dirs)
        stayed = []
        for kind, (_, _, remove) in KINDS.items():
            for squad in sorted(labels):
                for id_, name, _ in _listed(kind, squad):
                    # An image goes by its tag, when it has one: by id, one with two tags needs `-f`.
                    target = name if kind == "image" and "<none>" not in name else id_
                    try:
                        docker_cli.run([*remove, target])
                    except InfraError as exc:
                        stayed.append(f"not removed: {kind} {name}: {exc}")
        if scratch.exists():
            try:
                _remove_tree(scratch)
            except OSError as exc:
                stayed.append(f"not removed: folder {scratch}: {exc}")
        return stayed
