"""Docker commands: up, down, clean, setup. Each handler gets (args, root) and returns (json data, text)."""
from pathlib import Path

from .. import wiring
from ...pipeline.domain.stops import waits_for_main
from ...shared.adapters import settings_file
from ...shared.adapters.board_client import BoardClient
from ...shared.adapters.docker import images as docker_images
from ...shared.adapters.docker import volumes as docker_volumes
from ...shared.adapters.docker.containers import DockerContainers
from ...shared.adapters.run_state import RunState
from ...shared.domain.kinds import TASK_KINDS
from ...shared.domain.squad import Squad, label_of
from ...workspace.use_cases.setup import setup as workspace_setup
from ...workspace.use_cases.status import status as workspace_status


def _cmd_up(args, root):
    """Containers start with their step; `up` only makes sure the image is built."""
    image = docker_images.ensure_image(settings_file.load(root))
    return {"image": image}, f"image {image} ready"


def _cmd_down(args, root):
    """Stop every container of the workspace; groups and volumes stay (`clean` removes them)."""
    DockerContainers(settings_file.load(root)).stop_all()
    return {"down": True}, "containers stopped"


def _cmd_clean(args, root):
    """A task waiting for main with a stored session keeps the session volumes; --all removes them anyway and
    clears those sessions, so the task's next fix or review starts fresh instead of resuming a lost one."""
    sq, board = settings_file.load(root), BoardClient(root)
    holders = [i["key"] for i in board.call("list") if i["kind"] in TASK_KINDS and waits_for_main(i)
               and any(RunState(sq).load(i["key"])[f"{r}_session"] for r in ("engineer", "reviewer"))]
    if args.all:   # before the volumes go: a stopped clean never leaves a session id that points nowhere
        for key in holders:
            state = RunState(sq).load(key)
            state["engineer_session"] = state["reviewer_session"] = None
            RunState(sq).save(key, state)
        notes = [f"{key}: sessions cleared; its next fix or review starts fresh" for key in holders]
    else:
        notes = [f"{key}: session volumes kept (it waits for main); clean --all removes them" for key in holders]
    removed = docker_volumes.clean(sq, args.all, keep_tasks=set(holders))
    kept = workspace_status(wiring.workspace_ports(sq, board), sq)["kept"]
    text = "\n".join(removed + notes + [f"kept {k['key']}: {k['reason']}" for k in kept]) or "nothing to remove"
    return {"removed": removed, "waiting": holders, "sessions_cleared": bool(args.all and holders), "kept": kept}, text


def _cmd_setup(args, root):
    sq = Squad(root=Path(root).resolve(), base_branch="", max_parallel=0, max_attempts=0, gate_slots=0, profiles={},
               apps=[], label=label_of(str(root)))   # setup needs only the root: it must run before and without squad settings
    changed = workspace_setup(wiring.workspace_ports(sq, BoardClient(root)), sq)
    return {"changed": changed}, "\n".join(changed) or "already set up"
