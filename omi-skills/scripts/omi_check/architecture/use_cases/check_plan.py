"""check_plan: a plan may only create files inside the architecture layout.

Reads the plan's `Create:` lines (same pattern as omi-board's plan import:
`- Create: \\`path\\``) and returns (task, path, problem, fix) for each created
source path that would be `flat` and each created test path whose expected
source is neither on disk nor created by the same plan. The `skills.architecture`
flag gates nothing here; cli.py gates.
"""
import re

from ...walk import iter_files
from ...config import App
from ..domain import mirror
from ..domain.place import place_of
from .check_tree import _flat_fix, _is_flat, _packages, _test_stem

_TASK = re.compile(r"^#{1,3}\s+Task\s+(\d+)\s*:")
_CREATE = re.compile(r"^[-*]\s+Create:\s*(.*)$")
_BACKTICK = re.compile(r"`([^`]+)`")
_LINE_SUFFIX = re.compile(r":[0-9][0-9,\-–]*$")


def _create_paths(rest: str) -> list[str]:
    out = []
    for span in _BACKTICK.findall(rest):
        span = span.strip()
        if not span or " " in span or span.startswith("#"):
            continue
        out.append(_LINE_SUFFIX.sub("", span))
    return out


def _parse_creates(plan_text: str) -> list[tuple[int, str]]:
    """(task number, created path) for every `- Create:` backticked path in the plan."""
    found: list[tuple[int, str]] = []
    task = 0
    for line in plan_text.lstrip("\ufeff").splitlines():
        if m := _TASK.match(line):
            task = int(m.group(1))
        if m := _CREATE.match(line.strip()):
            for path in _create_paths(m.group(1)):
                found.append((task, path))
    return found


def _packages_for(cfg) -> dict[str, str]:
    """Package name -> project-relative folder, from existing __init__.py files."""
    packages: dict[str, str] = {}
    for app in cfg.apps:
        if app.stack not in ("plugin", "python"):
            continue
        rels = sorted(iter_files(cfg, app, (".py", ".js", ".mjs")))
        found = _packages(app.stack, rels)
        if app.stack == "plugin":
            found = {name: app.project_path(folder) for name, folder in found.items()}
        packages.update(found)
    # Fallback scan (Ruling): packages under any */scripts/<pkg>/ folder, even when no app
    # declares that tree — a plan may create a package folder that does not exist yet.
    for init in cfg.root.rglob("__init__.py"):
        rel = init.relative_to(cfg.root).as_posix()
        parts = rel.split("/")[:-1]
        if "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and not parts[i + 1].endswith(".py"):
                packages.setdefault(parts[i + 1], "/".join(parts[: i + 2]))
    return packages


def _app_for(cfg, proj_path: str):
    """The app whose tree holds proj_path (longest matching path prefix), or None."""
    best = None
    for app in cfg.apps:
        if app.stack not in ("plugin", "python"):
            continue
        if app.path == "." or proj_path == app.path or proj_path.startswith(app.path + "/"):
            if best is None or len(app.path) > len(best.path):
                best = app
    if best is None:
        # Ruling: fall back to the path shape when no plugin/python app covers it
        # (e.g. a workspace declaring only go apps, but a plan creating plugin files).
        if "/scripts/" in f"/{proj_path}" or proj_path.startswith("scripts/"):
            best = App(".", "plugin")
        elif proj_path.startswith("src/"):
            best = App(".", "python")
    return best


def _app_rel(app, proj_path: str) -> str:
    if app.path == ".":
        return proj_path
    return proj_path[len(app.path) + 1:]


def check_plan(cfg, plan_text: str) -> list[tuple[int, str, str, str]]:
    """(task number, path, problem, fix) per `Create:` path outside the layout."""
    creates = _parse_creates(plan_text)
    created = {path for _, path in creates}
    packages = _packages_for(cfg)
    out: list[tuple[int, str, str, str]] = []
    for task, path in creates:
        app = _app_for(cfg, path)
        if app is None:
            continue
        rel = _app_rel(app, path)
        place = place_of(rel, app.stack)
        # Source file in a package: flat when it sits outside a layer folder.
        if place is not None:
            if _is_flat(app.stack, rel, place):
                out.append((task, path,
                            f"{place.feature or 'package'} file outside a layer folder: flat",
                            _flat_fix(rel, place)))
            continue
        # Plugin/python path shapes with no app covering them: place_of returns None
        # only outside packages; a scripts/<pkg>/... path already placed above is flat
        # iff its layer is missing (handled by place_of/_is_flat). Tests fall through.
        # Test file: its expected source must exist on disk or be created by this plan.
        probe = path if app.stack == "plugin" else rel
        expected = mirror.expected_source(probe, app.stack, packages)
        if expected is None:
            continue
        expected_proj = expected if app.stack == "plugin" else app.project_path(expected)
        if expected in created or expected_proj in created:
            continue
        if (cfg.root / expected_proj).is_file():
            continue
        stem = _test_stem(rel)
        candidates = [c for c in created if c.rsplit("/", 1)[-1].rsplit(".", 1)[0] == stem]
        fix = "test one module per file"
        if len(candidates) == 1:
            src = candidates[0]
            src_app = _app_rel(app, src) if src.startswith(app.path + "/") else src
            fix = "rename to " + app.project_path(mirror.expected_test(src_app, app.stack, packages)) \
                if app.stack == "python" else f"rename to {mirror.expected_test(src, app.stack, packages)}"
        out.append((task, path,
                    f"test does not mirror an existing module (expected {expected}): mirror",
                    fix))
    return out
