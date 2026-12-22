"""Shared pure path/layout helpers (no I/O): packages, flat, test files, mirror fixes."""
from . import mirror
from .place import Place

CODE_SUFFIXES = (".py", ".js", ".mjs")
PY_FIX = "{domain,use_cases,adapters}/"
JS_FIX = "{model,use-cases,api,components}/"


def packages(stack: str, rels: list[str]) -> dict[str, str]:
    """Package name -> folder (app-relative for python, project-relative for plugin),
    for every folder with `__init__.py` under `src/` (python) or after `scripts/` (plugin).
    The plugin form is `<plugin>/scripts/<pkg>/...`, so find `scripts` anywhere."""
    found: dict[str, str] = {}
    folders = sorted({rel.rsplit("/", 1)[0] if "/" in rel else "" for rel in rels
                      if rel.rsplit("/", 1)[-1] == "__init__.py"})
    for folder in folders:
        parts = folder.split("/") if folder else []
        if stack == "python":
            if len(parts) >= 2 and parts[0] == "src":
                found.setdefault(parts[1], f"src/{parts[1]}")
        elif "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and not parts[i + 1].endswith(".py"):
                found.setdefault(parts[i + 1], "/".join(parts[: i + 2]))
    return found


def flat_fix(rel: str, p: Place) -> str:
    fix = JS_FIX if rel.endswith((".js", ".mjs")) else PY_FIX
    if p.feature is None:
        return f"move into shared/{fix}"
    return f"move into {p.feature}/{fix}"


MISNAMED_FIX = "rename it: the gate treats this name as a test file"
WRAPPER_FIX = "move it into an entry/ module and call that module's main"


def is_wrapper_file(rel: str) -> bool:
    """For plugin apps: a `.py` directly in a folder named `scripts` (not inside a package folder)."""
    parts = rel.split("/")
    return rel.endswith(".py") and len(parts) >= 2 and parts[-2] == "scripts"


def wrapper_fix() -> str:
    return WRAPPER_FIX


def is_flat(stack: str, rel: str, p: Place) -> bool:
    """A package code file with no layer. Package-root `__main__` is allowed, and `__init__.py`
    only marks a folder (feature/shared/entry/layer packages) — it carries no responsibility
    to move. Entry scripts run by path are not in a package (place is None)."""
    if p.layer is not None:
        return False
    name = rel.rsplit("/", 1)[-1]
    if name == "__init__.py":
        return False
    parts = rel.split("/")
    # Package root: src/<pkg>/__main__.py (python) or .../scripts/<pkg>/__main__.py (plugin).
    if name == "__main__.py":
        if stack == "python" and len(parts) == 3 and parts[0] == "src":
            return False
        if stack == "plugin" and "scripts" in parts and len(parts) - parts.index("scripts") == 3:
            return False
    return True


def mirror_fix(stem: str, candidates: list[str], app, packages_map: dict[str, str],
               test_path: str | None = None) -> str:
    """One distinct existing source module of `stem` -> name its mirrored test; else generic."""
    distinct = sorted(set(candidates))
    if len(distinct) != 1:
        return "test one module per file"
    if app.stack == "plugin":
        expected = mirror.expected_test(distinct[0], app.stack, packages_map)
    else:
        src_app_rel = distinct[0]
        if app.path != "." and src_app_rel.startswith(app.path + "/"):
            src_app_rel = src_app_rel[len(app.path) + 1:]
        expected = app.project_path(mirror.expected_test(src_app_rel, app.stack, packages_map))
    if test_path is not None and expected == test_path:
        return "test one module per file"
    return f"rename to {expected}"


def is_test_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name.startswith("test_") and name.endswith(".py") or name.endswith(".test.js") or name.endswith(".test.mjs")


def misnamed_test(rel: str) -> bool:
    """A source file named like a test: the gate would run it, yet it is not under `tests/`."""
    return is_test_file(rel) and "tests" not in rel.split("/")[:-1]


def test_stem(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1]
    if name.endswith(".test.mjs"):
        return name[: -len(".test.mjs")]
    if name.endswith(".test.js"):
        return name[: -len(".test.js")]
    if name.startswith("test_") and name.endswith(".py"):
        return name[len("test_"):-3]
    return name.rsplit(".", 1)[0]


def layers_fix(src: Place, dst: Place | None, mod: str, is_js: bool) -> str:
    if src.layer is None:
        return "move into a layer folder first"
    if dst is not None and dst.package != src.package:
        return "go through a port in ports.py, implemented in adapters/"
    if dst is not None and dst.layer is not None:
        if src.layer in ("domain", "model"):
            return "depend on domain only; move I/O and cross-layer use behind ports"
        return f"depend on {src.layer}'s allowed layers (domain/ports), not {dst.layer}"
    top = mod.split("/", 1)[0].split(".", 1)[0] if is_js else mod.split(".", 1)[0]
    return f"move I/O ({top}) behind a port in ports.py, implemented in adapters/"
