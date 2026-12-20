"""Workspace ports: the outside capabilities the workspace use cases call (protocols + the Ports bundle)."""
from dataclasses import dataclass
from typing import Protocol


class Board(Protocol):
    def call(self, *args: str, stdin: str | None = None): ...


class Containers(Protocol):
    def ensure_daemon(self) -> None: ...
    def resources(self) -> dict: ...


class State(Protocol):
    def load(self, key: str) -> dict: ...


class Git(Protocol):
    def run(self, repo, *args: str, check: bool = True) -> str: ...


class OmiSetup(Protocol):
    """Main's role file and skill deny list, in this workspace."""
    def ensure_role_file(self) -> bool:
        """Create `.claude/AGENTS.md` from the template when missing; True when it was created."""
    def denied(self) -> list[str]: ...
    def apply_isolation(self, skills: list[str]) -> None: ...


class Locks(Protocol):
    def held(self, name: str) -> bool: ...


class Runs(Protocol):
    def names(self, key: str, pattern: str) -> list[str]: ...


@dataclass(frozen=True)
class Ports:
    board: Board | None   # only setup passes None
    containers: Containers
    state: State
    git: Git
    omi_setup: OmiSetup
    locks: Locks
    runs: Runs
