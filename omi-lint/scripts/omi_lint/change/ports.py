"""The branch's change, as the check_change use case reads it."""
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

    def uncommitted(self) -> int:
        """How many files differ from HEAD without being committed."""
        ...

    def has_test(self, name: str) -> bool:
        """Whether a test function/method named `name` exists at HEAD."""
        ...
