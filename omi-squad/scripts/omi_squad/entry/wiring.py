"""Wiring: build each feature's Ports from the workspace's adapters (the only place that builds a Ports)."""
from datetime import datetime

from ..agents.ports import Ports as AgentsPorts
from ..plan.adapters.hub_repos import HubRepos
from ..plan.ports import Ports as PlanPorts
from ..shared.adapters.board_client import BoardClient
from ..shared.adapters.container_jobs import ContainerJobs
from ..shared.adapters.docker import cli as docker_cli
from ..shared.adapters.docker.containers import DockerContainers
from ..shared.adapters.git import Git
from ..shared.adapters.harness import registry as harness_registry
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


class _Daemon:
    def ensure_daemon(self) -> None:
        docker_cli.ensure_daemon()


def plan_ports(sq: Squad, board: BoardClient) -> PlanPorts:
    return PlanPorts(board=board, git=Git(), repos=HubRepos(sq), state=RunState(sq), containers=_Daemon())


def agents_ports(sq: Squad, board: BoardClient) -> AgentsPorts:
    containers = DockerContainers(sq)
    return AgentsPorts(board=board, containers=containers, jobs=ContainerJobs(sq, containers),
                       state=RunState(sq), harnesses=_Harnesses(), clock=_Clock(), files=RealFiles(), slot_lock=SlotLock(sq))
