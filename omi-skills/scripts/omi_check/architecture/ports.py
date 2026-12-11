"""Ports the architecture use cases need: imports of one source text."""
from typing import Protocol, runtime_checkable


@runtime_checkable
class ImportReader(Protocol):
    """(line, absolute module) per import; `module` is the importing file's own name."""

    def imports(self, text: str, module: str) -> list[tuple[int, str]]:
        ...
