"""Release ports: the outside capabilities the release use cases call (protocols + the Ports bundle)."""
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class Board(Protocol):
    def call(self, *args: str, stdin: str | None = None): ...


class Git(Protocol):
    def run(self, repo, *args: str, check: bool = True) -> str: ...
    def gh(self, repo, *args: str) -> str: ...
    def fast_forward(self, repo, ref: str) -> bool:
        """`merge -q --ff-only <ref>` in `repo`, its output on the terminal; False when it cannot fast-forward."""


class Containers(Protocol):
    def ensure(self, owner: str, display: str, *, home: str | None, work: bool) -> str: ...
    def write_file(self, name: str, path: str, text: str) -> None: ...
    def remove_group(self, owner: str) -> None: ...


class Jobs(Protocol):
    def job(self, name: str, job_name: str, *args: str) -> dict: ...


class Images(Protocol):
    def ensure_image(self) -> str: ...


class Repos(Protocol):
    def repo_of(self, app_path: str) -> str: ...


class Plan(Protocol):
    """The plan use case release calls, bound to this workspace."""
    def sync(self, repo: str) -> None: ...


class Quality(Protocol):
    """The quality gate release calls, bound to this workspace, and its release-notes lines."""
    def require_accepted(self, repo: str, sha: str) -> list[dict]: ...
    def not_verified(self, rows: list[dict]) -> list[str]: ...


class Units(Protocol):
    """A repo's release units, their tags and their commits."""
    def plugins(self, host: Path) -> list[dict] | None: ...
    def last_tag(self, host: Path, pattern: str) -> str | None: ...
    def commits(self, host: Path, since: str | None, folder: str | None = None) -> tuple[list[str], list[str]]: ...


class Files(Protocol):
    """The files a release reads and writes: CHANGELOGs, versions, the workspace setting, the pending release."""
    def exists(self, path: Path) -> bool: ...
    def read(self, path: Path) -> str | None: ...
    def write(self, path: Path, text: str) -> None: ...
    def set_version(self, path: Path, version: str) -> None: ...
    def pending(self, repo: str) -> dict | None: ...
    def save_pending(self, repo: str, data: dict) -> None: ...
    def remove_pending(self, repo: str) -> None: ...


class Clock(Protocol):
    def today(self) -> str:
        """Today's UTC date, YYYY-MM-DD."""


class Warnings(Protocol):
    """A line the user sees that stops nothing."""
    def warn(self, text: str) -> None: ...


@dataclass(frozen=True)
class Ports:
    board: Board
    git: Git
    containers: Containers
    jobs: Jobs
    images: Images
    repos: Repos
    plan: Plan
    quality: Quality
    units: Units
    files: Files
    clock: Clock
    warnings: Warnings
