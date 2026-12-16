"""Ports the architecture use cases need: imports of one source text, and files."""
from pathlib import Path
from typing import Protocol, runtime_checkable

from .domain.dependency import IoCall


@runtime_checkable
class ImportReader(Protocol):
    """(line, absolute module) per import; `module` is the importing file's own name."""

    def imports(self, text: str, module: str) -> list[tuple[int, str]]:
        ...

    def io_calls(self, text: str) -> list[IoCall]:
        """File I/O looking calls of one source text (none for languages not read)."""
        ...

    def protocol_methods(self, text: str) -> list[tuple[int, str, str]]:
        """(line, class, method) of each Protocol class method; [] for languages not read."""
        ...

    def attribute_names(self, text: str) -> set[str]:
        """Attribute names used in one source text; empty for languages not read."""
        ...


@runtime_checkable
class FileSource(Protocol):
    """Files of an app, their texts and existence (the walk and the filesystem)."""

    def files(self, cfg, app, exts) -> list[str]:
        """Project-relative paths of an app's files ending in one of `exts`."""
        ...

    def read(self, path: Path) -> str:
        """Text of one file; raises OSError when it cannot be read."""
        ...

    def exists(self, path: Path) -> bool:
        """Whether a file is there (the plan check's on-disk probe)."""
        ...
