"""Wiring: build each feature's Ports from the workspace's adapters (the only place that builds a Ports)."""
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

from ..agents.ports import Ports as AgentsPorts
from ..agents.use_cases import agent_run as agents_agent_run
from ..agents.use_cases import build_packet
from ..agents.use_cases import collect as agents_collect
from ..agents.use_cases import dispatch as agents_dispatch
from ..agents.use_cases import rescue as agents_rescue
from ..agents.use_cases import slots as agents_slots
from ..agents.use_cases import write_lint_task as agents_write_lint_task
from ..pipeline.adapters.merge_lock import MergeLock
from ..pipeline.ports import Ports as PipelinePorts
from ..plan.adapters.hub_repos import HubRepos
from ..plan.ports import Ports as PlanPorts
from ..plan.use_cases import sync as plan_sync
from ..quality.adapters.host_docker import HostDocker
from ..quality.adapters.report_files import ReportFiles
from ..quality.ports import Ports as QualityPorts
from ..quality.use_cases import accept as quality_accept
from ..release.adapters.plugin_files import PluginFiles
from ..release.ports import Ports as ReleasePorts
from ..release.use_cases import full_suite as release_full_suite
from ..shared.adapters.board_client import BoardClient
from ..shared.adapters.container_jobs import ContainerJobs
from ..shared.adapters.live_signs import LiveSigns
from ..shared.adapters.docker import images as docker_images
from ..shared.adapters.docker.containers import DockerContainers
from ..shared.adapters.git import Git
from ..shared.adapters.harness import registry as harness_registry
from ..shared.adapters.settings_file import repo_of
from ..shared.adapters.run_files import RunFiles
from ..shared.adapters.run_state import RunState
from ..shared.adapters.stderr_warnings import StderrWarnings
from ..shared.domain.errors import SquadError
from ..shared.domain.paths import runs_dir
from ..agents.adapters.feedback_board import FeedbackBoard
from ..agents.adapters.files import RealFiles
from ..agents.adapters.slot_lock import SlotLock
from ..shared.domain.squad import Squad
from ..workspace.adapters.omi_setup import OmiSetup
from ..workspace.ports import Ports as WorkspacePorts


class _Harnesses:
    def adapter(self, name):
        return harness_registry.adapter(name)


class _Clock:
    def now(self) -> datetime:
        return datetime.now().astimezone()


TEMPLATES = Path(__file__).resolve().parents[3] / "templates"


class _Templates:
    """The plugin's `templates/` texts: `<role>/<name>`, or `<name>` at the top when `role` is empty."""

    def text(self, role: str, name: str) -> str:
        return (TEMPLATES / role / name).read_text(encoding="utf-8")


class _AgentsFiles(RunFiles, RealFiles):
    """The packet's workspace copies (RealFiles) and the task's run folder (RunFiles, whose `exists` wins)."""


class _PlanRuns(RunFiles):
    """A plan review's run folder (a draft or a finished plan), and the workspace design folders it copies into
    `design/`."""

    def remove_tree(self, path: str) -> None:
        shutil.rmtree(path, ignore_errors=True)

    def copy_design(self, key: str, rel: str) -> None:
        src = Path(self.sq.root) / rel
        if not src.is_dir():
            raise SquadError(f"{rel}: no such design folder")
        target = Path(runs_dir(self.sq, key)) / "design" / src.name
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(src, target)


def plan_ports(sq: Squad, board: BoardClient) -> PlanPorts:
    signs = LiveSigns(board)
    return PlanPorts(board=board, git=Git(), repos=HubRepos(sq), state=RunState(sq),
                     containers=DockerContainers(sq), agents=_Agents(sq, board, signs=signs),
                     locks=MergeLock(sq, signs=signs), runs=_PlanRuns(sq), images=_Images(sq))


def agents_ports(sq: Squad, board: BoardClient, signs=None) -> AgentsPorts:
    containers = DockerContainers(sq)
    return AgentsPorts(board=board, containers=containers, jobs=ContainerJobs(sq, containers),
                       state=RunState(sq), harnesses=_Harnesses(), clock=_Clock(), files=_AgentsFiles(sq),
                       repos=_AppRepos(sq), slot_lock=SlotLock(sq), templates=_Templates(),
                       warnings=StderrWarnings(),
                       feedback=FeedbackBoard(sq.field_feedback, Path(sq.root).name) if sq.field_feedback else None,
                       signs=signs)


class _AppRepos:
    def __init__(self, sq: Squad):
        self.sq = sq

    def repo_of(self, app_path: str) -> str:
        return repo_of(self.sq.root, app_path)


class _Agents:
    """The agents use cases the pipeline calls, each on a fresh agents Ports of this workspace."""

    def __init__(self, sq: Squad, board: BoardClient, signs=None):
        self.sq, self.board, self.signs = sq, board, signs

    def _ports(self) -> AgentsPorts:
        return agents_ports(self.sq, self.board, signs=self.signs)

    def claim(self, kind: str, key: str) -> str:
        return agents_slots.claim(self._ports(), self.sq, kind, key)

    def release(self, slot: str) -> None:
        agents_slots.release(self._ports(), self.sq, slot)

    def last_run(self, key: str, role: str) -> dict | None:
        return agents_dispatch.last_run(self._ports(), key, role)

    def agent_run(self, key: str, **kwargs):
        return agents_agent_run.agent_run(self._ports(), self.sq, key, **kwargs)

    def collect(self, key: str, finished: bool = False):
        return agents_collect.collect(self._ports(), key, finished=finished)

    def rescue(self, key: str) -> None:
        agents_rescue.rescue(self._ports(), self.sq, key)

    def record_runs(self, key: str) -> None:
        agents_collect.record_runs(self._ports(), key)

    def check_design(self, key: str) -> None:
        build_packet.check_design(self._ports(), self.sq, self.board.show(key))

    def refresh_packet(self, key: str) -> None:
        build_packet.build(self._ports(), self.sq, key, f"task/{key}")

    def write_lint_task(self, key: str) -> None:
        agents_write_lint_task.write_lint_task(self._ports(), self.sq, key)

    def dispatch(self, key: str, profile: str | None, model: str | None, effort: str | None):
        return agents_dispatch.dispatch(self._ports(), self.sq, key, profile, model, effort)

    def resume(self, key: str, message_file: str, profile: str | None = None, prefer: str | None = None):
        return agents_dispatch.resume(self._ports(), self.sq, key, message_file, profile=profile, prefer=prefer)


class _ReleaseSuite:
    """release's full suite, on a fresh release Ports of this workspace."""

    def __init__(self, sq: Squad, board: BoardClient):
        self.sq, self.board = sq, board

    def full_suite(self, sq: Squad, repo: str, owner: str = "release") -> tuple[bool, str]:
        return release_full_suite.full_suite(release_ports(self.sq, self.board), sq, repo, owner=owner)


class _Plan:
    """The plan use cases the pipeline calls, each on a fresh plan Ports of this workspace."""

    def __init__(self, sq: Squad, board: BoardClient):
        self.sq, self.board = sq, board

    def sync(self, repo: str) -> None:
        plan_sync.sync(plan_ports(self.sq, self.board), self.sq, repo)

    def repos(self) -> list[str]:
        return plan_ports(self.sq, self.board).repos.repos()

    def push_base(self, repo: str) -> None:
        plan_ports(self.sq, self.board).repos.push_base(repo)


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


class _Threads:
    """Each key's work in its own thread; `done` calls are serialised by one lock."""

    def each(self, work, keys, done) -> None:
        lock = threading.Lock()

        def one(key):
            stop = work(key)
            with lock:
                done(key, stop)

        threads = [threading.Thread(target=one, args=(k,)) for k in keys]
        for t in threads:
            t.start()
        for t in threads:
            t.join()


def pipeline_ports(sq: Squad, board: BoardClient) -> PipelinePorts:
    containers = DockerContainers(sq)
    signs = LiveSigns(board)
    return PipelinePorts(board=board, containers=containers, jobs=ContainerJobs(sq, containers), state=RunState(sq),
                         agents=_Agents(sq, board, signs=signs), repos=_AppRepos(sq), release_suite=_ReleaseSuite(sq, board), git=Git(),
                         plan=_Plan(sq, board), harnesses=_Harnesses(), images=_Images(sq), files=_RunFiles(),
                         runs=_PlanRuns(sq), merge_lock=MergeLock(sq, signs=signs), parallel=_Threads(),
                         warnings=StderrWarnings())


def quality_ports(sq: Squad, board: BoardClient) -> QualityPorts:
    files = ReportFiles(sq, board, Git())
    signs = LiveSigns(board)
    return QualityPorts(board=board, agents=_Agents(sq, board, signs=signs), containers=DockerContainers(sq), plan=_Plan(sq, board),
                        release=PluginFiles(sq), reports=files, docs=files, git=files, state=files,
                        locks=MergeLock(sq, signs=signs), host_docker=HostDocker(sq),
                        warnings=StderrWarnings(), signs=signs)


class _Quality:
    """The quality gate release calls, on a fresh quality Ports of this workspace."""

    def __init__(self, sq: Squad, board: BoardClient):
        self.sq, self.board = sq, board

    def require_accepted(self, repo: str, sha: str) -> list[dict]:
        return quality_accept.require_accepted(quality_ports(self.sq, self.board), self.sq, repo, sha)

    def not_verified(self, rows: list[dict]) -> list[str]:
        return quality_accept.not_verified(rows)


class _UtcDate:
    def today(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def release_ports(sq: Squad, board: BoardClient) -> ReleasePorts:
    containers = DockerContainers(sq)
    files = PluginFiles(sq)
    return ReleasePorts(board=board, git=Git(), containers=containers, jobs=ContainerJobs(sq, containers),
                        images=_Images(sq), repos=_AppRepos(sq), plan=_Plan(sq, board), quality=_Quality(sq, board),
                        units=files, files=files, clock=_UtcDate(), warnings=StderrWarnings())


def workspace_ports(sq: Squad, board: BoardClient | None) -> WorkspacePorts:
    """`board` is None for setup, which uses only `omi_setup` and must run where omi-board is not installed."""
    return WorkspacePorts(board=board, containers=DockerContainers(sq), state=RunState(sq), git=Git(),
                          omi_setup=OmiSetup(sq), locks=MergeLock(sq), runs=RunFiles(sq))
