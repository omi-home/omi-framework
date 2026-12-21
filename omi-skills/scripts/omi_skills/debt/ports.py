"""What the debt use case needs from outside."""
from pathlib import PurePath
from typing import Protocol


class Hits(Protocol):
    def hits(self, root: PurePath, folder: str, marker: str) -> list[tuple[str, int, str]] | None:
        """(path, line, text) of each marker line; None when git is not usable."""
        ...


class Blame(Protocol):
    def blame(self, root: PurePath, path: str, line: int) -> str: ...
