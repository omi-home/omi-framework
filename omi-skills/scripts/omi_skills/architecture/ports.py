"""Ports the architecture use cases need: imports of one source text, and files."""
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

    def definitions(self, text: str) -> list[tuple[int, str]]:
        """(line, name) of each top-level def and class; [] for languages not read."""
        ...

    def attribute_names(self, text: str) -> set[str]:
        """Attribute names used in one source text; empty for languages not read."""
        ...


@runtime_checkable
class GoReader(Protocol):
    """What the Go check reads from source text and go.mod."""

    def imports(self, text: str) -> list[tuple[int, str]]:
        """(line, import path) of each import declaration."""
        ...

    def module(self, go_mod: str) -> str | None:
        """The module path of a go.mod text, None when it has none."""
        ...

    def generated(self, text: str) -> bool:
        """True when a `// Code generated ... DO NOT EDIT.` line comes before `package`."""
        ...


@runtime_checkable
class WebReader(Protocol):
    """What the React and Next.js check reads from source text and tsconfig.json."""

    def imports(self, text: str, rel: str, aliases: dict[str, str]) -> list[tuple[int, str]]:
        """(line, app-relative path without extension, or the bare specifier) per import."""
        ...

    def fetch_calls(self, text: str) -> list[int]:
        """Lines with a call of the global `fetch(`."""
        ...

    def aliases(self, tsconfig: str | None, has_src: bool) -> dict[str, str]:
        """Alias prefix -> app-relative folder prefix."""
        ...
