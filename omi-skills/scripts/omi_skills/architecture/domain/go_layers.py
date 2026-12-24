"""Placing Go files and imports by a declared layer table (pure).

Folders match by whole path parts, longest first: `internal/app` holds
`internal/app/x.go` but not `internal/application/x.go`."""
from .library_rules import is_go_io
from omi_skills.shared.domain.layer_table import LayerTable


def _parts(rel: str) -> list[str]:
    return [p for p in rel.replace("\\", "/").removeprefix("./").split("/") if p]


def layer_of(table: LayerTable, rel: str) -> str | None:
    """The longest listed folder holding the app-relative file or package, or None."""
    parts = _parts(rel)
    best = None
    for folder in table.imports:
        folder_parts = folder.split("/")
        if parts[: len(folder_parts)] == folder_parts and (best is None or len(folder_parts) > len(best.split("/"))):
            best = folder
    return best


def flat_fix(table: LayerTable, rel: str) -> str | None:
    """Fix text for a `.go` file under `internal/` in no listed folder; None otherwise."""
    parts = _parts(rel)
    if parts[:1] != ["internal"] or not parts[-1].endswith(".go") or "e2e" in parts[:-1]:
        return None
    if layer_of(table, rel) is not None:
        return None
    listed = ", ".join(sorted(table.imports))
    return f"move into one of the declared layers: {listed}"


def _allowed(table: LayerTable, src: str) -> tuple[str, ...]:
    return table.imports.get(src, ())


def problem(table: LayerTable, src: str, package: str, folder: str | None) -> tuple[str, str] | None:
    """(problem, fix) of one import, or None when the table allows it.

    `src` and `folder` are app-relative folders; `folder` None means another module.
    A folder in no listed layer is no finding here: `flat` reports its files."""
    if src not in table.imports:
        return None
    if folder is not None:
        parts = _parts(folder)
        if parts[:1] == ["cmd"]:
            allowed = _allowed(table, src)
            names = ", ".join(allowed + (src,)) if allowed else src
            return (f"{src} imports {package} (cmd/)",
                    f"move the shared code out of cmd/: {src} may import {names}")
        dst = layer_of(table, folder)
        if dst is None:
            return None
        if dst == src:
            return None
        if dst in _allowed(table, src):
            return None
        allowed = _allowed(table, src)
        may = ", ".join(allowed) if allowed else "no other layer"
        return (f"{src} imports {dst} ({package})",
                f"{src} may import {may}")
    if src in table.pure and is_go_io(package):
        return (f"{src} imports {package} (I/O)",
                "move the I/O behind a port in a non-pure layer")
    return None
