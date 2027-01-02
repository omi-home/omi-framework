"""Where a file of a TypeScript API sits: area, feature, layer (pure)."""
import re

from ...shared.domain.stacks import TEST_DIRS, WEB_EXTS
from .web_layout import WebPlace

TYPESCRIPT_LAYERS = ("domain", "use-cases", "adapters")
_PORTS_FILE = "ports.ts"
# an import names the ports file without its extension or with the compiled one
_PORTS_TARGETS = (_PORTS_FILE, "ports", "ports.js")
_LAYER_FIX = "{domain,use-cases,adapters}/ or ports.ts"
_NO_SOURCE = re.compile(r"\.(d|test|spec)\.(ts|tsx|js|jsx)$")


def _parts(rel: str) -> list[str]:
    return [p for p in rel.removeprefix("./").split("/") if p]


def _layer(inside: list[str]) -> str | None:
    """The layer of a path given from its feature's (or shared's) folder on."""
    if len(inside) == 1 and inside[0] in _PORTS_TARGETS:
        return "ports"
    return inside[0] if inside and inside[0] in TYPESCRIPT_LAYERS else None


def typescript_place(rel: str, stack: str) -> WebPlace | None:
    """App-relative file, folder or import path -> WebPlace; None for config, `*.d.ts`, tests and the rest."""
    parts = _parts(rel)
    if stack != "typescript" or len(parts) < 2 or parts[0] != "src":
        return None
    if any(p in TEST_DIRS for p in parts[:-1]) or _NO_SOURCE.search(parts[-1]):
        return None
    if parts[1] == "entry":
        return WebPlace("entry", None, None)
    if parts[1] == "shared":
        return WebPlace("shared", None, _layer(parts[2:]))
    if parts[1] == "features" and len(parts) > 2:
        return WebPlace("feature", parts[2], _layer(parts[3:]))
    return None


def typescript_flat_fix(rel: str, stack: str) -> str | None:
    """None when the file is well placed, else where it goes."""
    place = typescript_place(rel, stack)
    if place is None or place.area == "entry" or not rel.endswith(WEB_EXTS):
        return None
    if place.layer in TYPESCRIPT_LAYERS or (place.layer == "ports" and rel.endswith("/" + _PORTS_FILE)):
        return None
    home = place.feature or "shared"
    if place.area == "feature" and len(_parts(rel)) == 3:
        home = "<feature>"
    return f"move into {home}/{_LAYER_FIX}"
