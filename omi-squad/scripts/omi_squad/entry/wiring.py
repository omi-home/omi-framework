"""Wiring: build each feature's Ports from the workspace's adapters (the only place that builds a Ports)."""
import shutil
from datetime import datetime
from pathlib import Path

from ..agents.ports import Ports as AgentsPorts
from ..agents.use_cases import agent_run as agents_agent_run
from ..agents.use_cases import collect as agents_collect
from ..agents.use_cases import dispatch as agents_dispatch
from ..agents.use_cases import slots as agents_slots
from ..pipeline.adapters.merge_lock import MergeLock
from ..pipeline.domain.stops import Stop
from ..pipeline.ports import Ports as PipelinePorts
from ..plan.adapters.hub_repos import HubRepos
from ..plan.ports import Ports as PlanPorts
from ..plan.use_cases import sync as plan_sync
from ..shared.adapters.board_client import BoardClient
from ..shared.adapters.container_jobs import ContainerJobs
from ..shared.adapters.docker import images as docker_images
from ..shared.adapters.docker import volumes as docker_volumes
from ..shared.adapters.docker.containers import DockerContainers
from ..shared.adapters.git import Git
from ..shared.adapters.harness import registry as harness_registry
from ..shared.adapters.settings_file import repo_of
from ..shared.adapters.run_state import RunState
from ..agents.adapters.files import RealFiles
from ..agents.adapters.slot_lock import SlotLock
from ..shared.domain.squad import Squad


class _Harnesses:
    def adapter(self, name):
        return harness_registry.adapter(name)


class _Clock:
    def now(self) -> datetime:
        return datetime.now().astimezone()


def plan_ports(sq: Squad, board: BoardClient) -> PlanPorts:
    return PlanPorts(board=board, git=Git(), repos=HubRepos(sq), state=RunState(sq),
                     containers=DockerContainers(sq))


def agents_ports(sq: Squad, board: BoardClient) -> AgentsPorts:
    containers = DockerContainers(sq)
    return AgentsPorts(board=board, containers=containers, jobs=ContainerJobs(sq, containers),
                       state=RunState(sq), harnesses=_Harnesses(), clock=_Clock(), files=RealFiles(), slot_lock=SlotLock(sq))


class _PipelineContainers(DockerContainers):
    def remove_group(self, owner: str) -> None:
        docker_volumes.remove_group(self.sq, owner)


class _AppRepos:
    def __init__(self, sq: Squad):
        self.sq = sq

    def repo_of(self, app_path: str) -> str:
        return repo_of(self.sq.root, app_path)


class _Agents:
    """The agents use cases the pipeline calls, each on a fresh agents Ports of this workspace."""

    def __init__(self, sq: Squad, board: BoardClient):
        self.sq, self.board = sq, board

    def claim(self, kind: str, key: str) -> str:
        return agents_slots.claim(agents_ports(self.sq, self.board), self.sq, kind, key)

    def release(self, slot: str) -> None:
        agents_slots.release(agents_ports(self.sq, self.board), self.sq, slot)

    def release_held(self, kind: str, key: str) -> None:
        agents_slots.release_held(agents_ports(self.sq, self.board), self.sq, kind, key)

    def last_run(self, key: str, role: str) -> dict | None:
        return agents_dispatch.last_run(self.sq, key, role)

    def agent_run(self, key: str, **kwargs):
        return agents_agent_run.agent_run(agents_ports(self.sq, self.board), self.sq, key, **kwargs)

    def collect(self, key: str):
        return agents_collect.collect(agents_ports(self.sq, self.board), self.sq, key)


class _ReleaseSuite:
    def full_suite(self, sq: Squad, repo: str, owner: str = "release") -> tuple[bool, str]:
        from .. import release   # release imports this module: imported at call time to break the cycle
        return release.full_suite(sq, repo, owner=owner)


class _Plan:
    """The plan use cases the pipeline calls, each on a fresh plan Ports of this workspace."""

    def __init__(self, sq: Squad, board: BoardClient):
        self.sq, self.board = sq, board

    def sync(self, repo: str) -> None:
        plan_sync.sync(plan_ports(self.sq, self.board), self.sq, repo)


class _Images:
    def __init__(self, sq: Squad):
        self.sq = sq

    def ensure_image(self) -> str:
        return docker_images.ensure_image(self.sq)


class _RunFiles:
    def remove(self, path) -> None:
        """A file or a folder of a run; one already gone (a concurrent cleanup) is no error."""
        path = Path(path)
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)


class _Flow:
    """The run-flow steps still in `pipeline_flow` (Task 9 moves them into use cases)."""

    def __init__(self, sq: Squad, board: BoardClient):
        self.sq, self.board = sq, board

    def park(self, key: str, stop: Stop) -> Stop:
        from .. import pipeline_flow   # pipeline_flow imports this module: imported at call time to break the cycle
        return pipeline_flow._stop(self.sq, self.board, key, stop)

    def finish(self, result: list[Stop], all_merged: bool = False) -> list[Stop]:
        from .. import pipeline_flow   # see park
        return pipeline_flow._finish(self.sq, self.board, result, all_merged=all_merged)


def pipeline_ports(sq: Squad, board: BoardClient) -> PipelinePorts:
    containers = _PipelineContainers(sq)
    return PipelinePorts(board=board, containers=containers, jobs=ContainerJobs(sq, containers), state=RunState(sq),
                         agents=_Agents(sq, board), repos=_AppRepos(sq), release_suite=_ReleaseSuite(), git=Git(),
                         plan=_Plan(sq, board), harnesses=_Harnesses(), images=_Images(sq), files=_RunFiles(),
                         merge_lock=MergeLock(sq), flow=_Flow(sq, board))
