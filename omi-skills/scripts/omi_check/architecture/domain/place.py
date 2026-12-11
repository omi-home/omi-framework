"""Where a path or module sits: package, feature, layer (pure, stdlib only)."""
from dataclasses import dataclass

PY_LAYERS = ("domain", "use_cases", "adapters")
JS_LAYERS = ("model", "use-cases", "api", "components")
ALL_LAYERS = PY_LAYERS + JS_LAYERS + ("ports", "entry")


@dataclass(frozen=True)
class Place:
    package: str
    feature: str | None  # None for shared/ and entry/
    layer: str | None  # one of ALL_LAYERS, or None = flat / package root


def _layer_of(rest: list[str]) -> str | None:
    """Layer for the path parts after the feature (or after shared/)."""
    if not rest:
        return None
    first = rest[0]
    if first.endswith(".py"):
        return "ports" if first == "ports.py" else None
    if first.endswith((".js", ".mjs")) and len(rest) == 1:
        return None
    if first in PY_LAYERS or first in JS_LAYERS:
        return first
    return None


def _from_feature(pkg: str, rest: list[str]) -> Place | None:
    """rest = parts after the package folder; rest[0] is the feature/shared/entry."""
    if not rest:
        return Place(pkg, None, None)
    head, tail = rest[0], rest[1:]
    if head == "shared":
        return Place(pkg, None, _layer_of(tail))
    if head == "entry":
        return Place(pkg, None, "entry")
    if head == "web":
        return _web_place(pkg, tail)
    if len(rest) == 1:
        if head in ("__init__.py", "__main__.py"):
            return Place(pkg, None, None)
        # A flat feature file: <pkg>/<feature>.py, or a bare <pkg>/<feature>/ folder.
        stem = head[:-3] if head.endswith(".py") else head
        return Place(pkg, stem, None)
    # <pkg>/<feature>/<layer>/... or <pkg>/<feature>/ports.py|helpers.py
    if "/" not in head and not head.endswith((".py", ".js", ".mjs")):
        return Place(pkg, head, _layer_of(tail))
    return None


def _web_place(pkg: str, rest: list[str]) -> Place | None:
    """JS under <pkg>/web/: web/main.js is entry, web/<feature>/<layer>/x.js layers."""
    if not rest:
        return Place(pkg, None, None)
    if len(rest) == 1 and rest[0] in ("main.js", "main.mjs"):
        return Place(pkg, None, "entry")
    if len(rest) >= 2:
        feature = rest[0]
        layer = rest[1] if rest[1] in JS_LAYERS else None
        return Place(pkg, feature, layer)
    return Place(pkg, rest[0].rsplit(".", 1)[0], None)


def place_of(rel: str, stack: str) -> Place | None:
    """App-relative POSIX path -> Place, or None outside any package (tests, docs)."""
    parts = [p for p in rel.removeprefix("./").split("/") if p]
    if not parts:
        return None
    if stack == "python":
        # src/<pkg>/features/<feature>/... ; src/<pkg>/shared/... ; src/<pkg>/entry/...
        if parts[0] != "src" or len(parts) < 2:
            return None
        pkg = parts[1]
        rest = parts[2:]
        if rest and rest[0] == "features":
            if len(rest) < 2:
                return None
            return Place(pkg, rest[1], _layer_of(rest[2:]))
        return _from_feature(pkg, rest)
    # plugin: <plugin>/scripts/<pkg>/... or app-relative scripts/<pkg>/...
    if len(parts) >= 4 and parts[1] == "scripts" and parts[2] != "web":
        pkg, rest = parts[2], parts[3:]
        if pkg.endswith(".py"):
            return None  # an entry script run by path, no package
        return _from_feature(pkg, rest)
    if len(parts) >= 3 and parts[0] == "scripts" and not parts[1].endswith(".py"):
        return _from_feature(parts[1], parts[2:])
    # A bare <pkg>/<feature-or-layer>/... path (app == folder of the plugin repo root):
    # only when the rest clearly sits under a package folder.
    if len(parts) >= 2 and parts[0] == "web":
        return None
    return None


def module_place(module: str, packages: dict[str, str], stack: str) -> Place | None:
    """Dotted module -> Place via `packages` (package name -> its app-relative folder).

    None for the standard library / third party (top-level name not a known package).
    """
    if not module:
        return None
    parts = module.split(".")
    top = parts[0]
    if top not in packages:
        return None
    folder = packages[top].strip("/")  # e.g. omi-squad/scripts/omi_squad or src/app
    folder_parts = [p for p in folder.split("/") if p]
    # Project-relative folder -> app-relative folder for place_of.
    if stack == "python":
        prefix = folder_parts
    else:
        # folder ends with .../scripts/<pkg>; place_of wants that tail.
        prefix = folder_parts[-2:] if len(folder_parts) >= 2 else folder_parts
    rel = "/".join(prefix + parts[1:]) + ".py" if len(parts) > 1 else "/".join(prefix) + "/__init__.py"
    if stack == "python":
        # place_of for python expects src/<pkg>/...; rebuild the full tail.
        if len(parts) > 1 and parts[1] == "features":
            tail = parts[1:]
            rel = "/".join(prefix + tail) + ".py"
    return place_of(rel, stack)
