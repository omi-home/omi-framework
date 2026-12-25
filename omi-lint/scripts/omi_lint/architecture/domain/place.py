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
        # A module naming a layer package (`...quality.use_cases`) files as <layer>.py here.
        stem = first[:-3]
        if stem == "ports" or stem in PY_LAYERS:
            return stem
        return None
    if first in PY_LAYERS or first in JS_LAYERS:
        return first
    return None


def packages_of(rels) -> set[str]:
    """Package names directly under `scripts/` (a folder holding `__init__.py`).

    `omi-squad/scripts/jobs/` (scripts run by path) is not a package: it has no
    `__init__.py`, so entry scripts there are not package files and never flat.
    """
    out: set[str] = set()
    for rel in rels:
        parts = [p for p in str(rel).split("/") if p]
        if "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and parts[-1] == "__init__.py" and not parts[i + 1].endswith(".py"):
                out.add(parts[i + 1])
    return out


def script_dirs_of(rels) -> set[str]:
    """Project paths of every folder directly under `scripts/` in `rels`
    (`<plugin>/scripts/<dir>`), whether or not it holds `__init__.py`.

    The full prefix (not the bare folder name) keeps two plugins apart:
    `omi-squad/scripts/jobs` is a script folder, `omi-board/scripts/jobs` is not.
    """
    out: set[str] = set()
    for rel in rels:
        parts = [p for p in str(rel).split("/") if p]
        if "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and not parts[i + 1].endswith(".py"):
                out.add("/".join(parts[: i + 2]))
    return out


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
    return Place(pkg, head, _layer_of(tail))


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


def place_of(rel: str, stack: str, packages=None) -> Place | None:
    """App-relative POSIX path -> Place, or None outside any package (tests, docs).

    `packages` is the set of package names under `scripts/` (plugin) from the walk;
    a folder under `scripts/` not in it (no `__init__.py`, e.g. jobs/) is not a package.
    When omitted, every folder under `scripts/` counts as a package (pure helper).
    """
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
            feature = rest[1][:-3] if rest[1].endswith(".py") and len(rest) == 2 else rest[1]
            return Place(pkg, feature, _layer_of(rest[2:]))
        return _from_feature(pkg, rest)
    # plugin: <plugin>/scripts/<pkg>/... or app-relative scripts/<pkg>/...
    # A folder under scripts/ is a package only when it has __init__.py (jobs/ is not);
    # `packages` (set/dict of known packages, from the walk) gates that when given.
    known = None if packages is None else set(packages)
    if len(parts) >= 4 and parts[1] == "scripts" and parts[2] != "web":
        pkg, rest = parts[2], parts[3:]
        if pkg.endswith(".py") or (known is not None and pkg not in known):
            return None  # an entry script run by path, no package
        return _from_feature(pkg, rest)
    if len(parts) >= 3 and parts[0] == "scripts" and not parts[1].endswith(".py") \
            and (known is None or parts[1] in known):
        return _from_feature(parts[1], parts[2:])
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
    return place_of(rel, stack)
