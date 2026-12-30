"""The host's Docker around a quality control run: lists what is there, and removes what the run's throwaway
workspaces and Compose stacks made. Implements the quality HostDocker port."""
import json
import os
import shutil
from pathlib import Path, PurePosixPath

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
PROJECT = "com.docker.compose.project"
KINDS_RECORDED = ("volume", "network")   # what a run's record names, and its retry list holds
# Tabs: a working folder may hold spaces; it comes last, so even a tab in it stays in that field.
COMPOSE_ROW = "\t".join(["{{.ID}}", "{{.Names}}", f'{{{{.Label "{PROJECT}"}}}}',
                         f'{{{{.Label "{PROJECT}.working_dir"}}}}'])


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


def _inside(folder: str, scratch: PurePosixPath) -> bool:
    """`folder` is the scratch folder or below it, compared as whole path parts (`OMI-9-2` is not `OMI-9`)."""
    return bool(folder) and PurePosixPath(folder).parts[:len(scratch.parts)] == scratch.parts


def _remove(kind: str, remove: list[str], target: str, name: str, stayed: list[str]) -> bool:
    """Remove one thing; False, with a line in `stayed`, when it stayed."""
    try:
        docker_cli.run([*remove, target])
    except InfraError as exc:
        stayed.append(f"not removed: {kind} {name}: {exc}")
        return False
    return True


def _clean_compose(scratch: PurePosixPath, recorded: dict[str, set[str]] | None,
                   pending: dict[str, set[tuple[str, str]]]) -> list[str]:
    """Remove each Compose project started from the scratch folder (its working folder label, in the Docker host's
    form), and each project of `pending` (what an earlier clean left): its containers, then the volumes and networks
    of its project label that `recorded` (kind -> the names there before the run) does not name; None: no record,
    so none of them goes. Those are listed before any container goes: when that listing fails, nothing of the project
    goes. A project name that also runs from elsewhere keeps them, and only its containers from the scratch folder
    go. `pending` keeps each project with something still to remove, with the (kind, name) the run made and failed
    to remove. Returns a line for what stayed."""
    projects: dict[str, list[tuple[str, str]]] = {project: [] for project in pending}
    elsewhere = set()
    for line in docker_cli.lines(docker_cli.run(["docker", "ps", "-a", "--filter", f"label={PROJECT}",
                                                 "--format", COMPOSE_ROW])):
        id_, name, project, folder = [*line.split("\t", 3), "", "", ""][:4]
        if not project:
            continue
        if _inside(folder, scratch):
            projects.setdefault(project, []).append((id_, name))
        else:
            elsewhere.add(project)
    stayed = []
    for project, containers in sorted(projects.items()):
        left: set[tuple[str, str]] = set()
        failed = False
        listed: list[tuple[str, str]] = []
        if project not in elsewhere:
            try:
                listed = [(kind, name) for kind in ("volume", "network")
                          for name in docker_cli.lines(docker_cli.run(
                              ["docker", kind, "ls", "--filter", f"label={PROJECT}={project}",
                               "--format", "{{.Name}}"]))]
            except InfraError as exc:
                stayed.append(f"not removed: Compose project {project}: {exc}")
                pending[project] = pending.get(project, set())
                continue
        for id_, name in containers:
            failed = not _remove("container", KINDS["container"][2], id_, name, stayed) or failed
        if project in elsewhere:
            stayed.append(f"Compose project {project} also runs from outside the scratch folder: only its containers "
                          "from the scratch folder were removed, its volumes and networks stayed")
        for kind, name in listed:
            if recorded is None:
                stayed.append(f"not removed: {kind} {name}: no record of what was there before the run")
                failed = True   # not known to be the run's: never left out of a record
            elif name in recorded[kind]:
                stayed.append(f"kept: {kind} {name}: it was there before the run")
            elif not _remove(kind, ["docker", kind, "rm"], name, name, stayed):
                left.add((kind, name))
        if left or failed:
            pending[project] = left
        else:
            pending.pop(project, None)
    return stayed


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

    def _record_path(self, key: str) -> Path:
        """Beside the scratch folder, not in it: only the scratch folder is mounted in the agent's container."""
        return Path(qc_work_dir(self.sq, key)).with_name(f"{key}.docker.json")

    def _state(self, key: str) -> tuple[dict[str, set[str]] | None, dict[str, set[tuple[str, str]]], list[str]]:
        """The run's file: (recorded kind -> names, None when there is none or it cannot be read; the retry list,
        Compose project -> the (kind, name) a run made and failed to remove; the notes `record` left for the next
        `clean`). A file without a retry list or notes has empty ones."""
        try:
            data = json.loads(self._record_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, {}, []
        if not isinstance(data, dict):
            return None, {}, []
        try:
            recorded = {kind: set(data[kind]) for kind in KINDS_RECORDED}
        except (KeyError, TypeError):
            recorded = None
        try:
            retry = {project: {(kind, name) for kind in KINDS_RECORDED for name in names.get(f"{kind}s", [])}
                     for project, names in (data.get("retry") or {}).items()}
        except (AttributeError, TypeError):
            retry = {}
        notes = [str(line) for line in data.get("notes") or []] if isinstance(data.get("notes"), list) else []
        return recorded, retry, notes

    def _save(self, key: str, recorded: dict[str, set[str]] | None, retry: dict[str, set[tuple[str, str]]],
              notes: list[str]) -> None:
        data: dict = {kind: sorted(recorded[kind]) for kind in KINDS_RECORDED} if recorded is not None else {}
        data["retry"] = {project: {f"{kind}s": sorted(n for k, n in names if k == kind) for kind in KINDS_RECORDED}
                         for project, names in sorted(retry.items())}
        if notes:
            data["notes"] = notes
        path = self._record_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def record(self, key: str) -> None:
        """Write the names of the host's volumes and networks, before the agent starts: `clean` never removes those.
        What is on the retry list is left out, so the next `clean` tries it again; for a project on it without
        names (its listing failed) also what carries its project label and the old record does not name. When that
        listing fails too, the project stays on the list and the next `clean` names it."""
        old, retry, notes = self._state(key)
        left_out = set().union(*retry.values())
        for project, names in sorted(retry.items()):
            if names or old is None:   # no old record: nothing is known to be a run's
                continue
            try:
                left_out |= {(kind, name) for kind in KINDS_RECORDED
                             for name in docker_cli.lines(docker_cli.run(
                                 ["docker", kind, "ls", "--filter", f"label={PROJECT}={project}",
                                  "--format", "{{.Name}}"]))
                             if name not in old[kind]}
            except InfraError as exc:
                notes.append(f"not listed: Compose project {project}: {exc}; what of it was there then counts as "
                             "there before the run")
        recorded = {kind: {name for name in docker_cli.lines(docker_cli.run(["docker", kind, "ls", "--format",
                                                                             "{{.Name}}"]))
                           if (kind, name) not in left_out}
                    for kind in KINDS_RECORDED}
        self._save(key, recorded, retry, notes)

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
        its folder gone or not. A failed listing raises and keeps the folder: a later run finds the labels by it.
        The Compose stacks started from the folder go first: they carry no workspace label. Their volumes and networks
        go only when the run's `record` exists and does not name them; what of them stays goes on the retry list of
        the run's file, read again by the next `clean` whatever process runs it."""
        scratch = Path(qc_work_dir(self.sq, key))
        labels = self._labels.setdefault(key, set())
        labels.update(label_of(docker_path(Path(parent)))
                      for parent, dirs, _ in os.walk(scratch) if ".omi" in dirs)
        recorded, retry, notes = self._state(key)
        before = {project: set(names) for project, names in retry.items()}
        stayed = [*notes, *_clean_compose(PurePosixPath(docker_path(scratch)), recorded, retry)]
        if retry != before or notes:
            self._save(key, recorded, retry, [])
        for kind, (_, _, remove) in KINDS.items():
            for squad in sorted(labels):
                for id_, name, _ in _listed(kind, squad):
                    # An image goes by its tag, when it has one: by id, one with two tags needs `-f`.
                    target = name if kind == "image" and "<none>" not in name else id_
                    _remove(kind, remove, target, name, stayed)
        if scratch.exists():
            try:
                _remove_tree(scratch)
            except OSError as exc:
                stayed.append(f"not removed: folder {scratch}: {exc}")
        return stayed
