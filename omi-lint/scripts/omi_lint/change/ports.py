"""What the change use cases read and run: the branch's change and the project's commands."""
from typing import Protocol


class ChangeSource(Protocol):
    """The committed change of HEAD against its base: paths, diff and file texts."""

    def changed(self) -> list[str]:
        """Every path the change touches, in diff order."""
        ...

    def added(self) -> list[str]:
        """Paths the change adds (a rename's target included), in diff order."""
        ...

    def diff(self) -> str:
        """The unified diff of the whole change, with no context lines."""
        ...

    def base_text(self, path: str) -> str:
        """The file's text at the merge base, or "" when it is not there."""
        ...

    def head_text(self, path: str) -> str:
        """The file's text at HEAD, or "" when it is not there."""
        ...

    def folder(self, path: str) -> list[str]:
        """The repo-relative paths of the files directly in folder `path` at HEAD, sorted; "" for the root."""
        ...

    def uncommitted(self) -> int:
        """How many files differ from HEAD without being committed."""
        ...

    def has_test(self, name: str) -> bool:
        """Whether a test function/method named `name` exists at HEAD."""
        ...


class Shell(Protocol):
    """The project's own commands, as the run_linters use case runs them."""

    def run(self, command: str, cwd: str) -> int:
        """Run `command` in the workspace-relative folder `cwd`; its exit code."""
        ...
