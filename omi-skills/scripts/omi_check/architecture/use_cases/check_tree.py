"""check_tree: rules layers/flat/mirror/sections over each plugin/python app's tree."""
from ...model import Violation
from ...walk import iter_files
from ..adapters.js_imports import JsImports
from ..adapters.python_imports import PythonImports
from ..domain import dependency, divider, mirror
from ..domain.place import Place, place_of, module_place, packages_of

EXTS = (".py", ".js", ".mjs")
PY_FIX = "{domain,use_cases,adapters}/"
JS_FIX = "{model,use-cases,api,components}/"


def _packages(stack: str, rels: list[str]) -> dict[str, str]:
    """Package name -> folder (app-relative for python, project-relative for plugin),
    for every folder with `__init__.py` under `src/` (python) or after `scripts/` (plugin).
    The plugin form is `<plugin>/scripts/<pkg>/...`, so find `scripts` anywhere."""
    packages: dict[str, str] = {}
    folders = sorted({rel.rsplit("/", 1)[0] if "/" in rel else "" for rel in rels
                      if rel.rsplit("/", 1)[-1] == "__init__.py"})
    for folder in folders:
        parts = folder.split("/") if folder else []
        if stack == "python":
            if len(parts) >= 2 and parts[0] == "src":
                packages.setdefault(parts[1], f"src/{parts[1]}")
        elif "scripts" in parts:
            i = parts.index("scripts")
            if i + 1 < len(parts) and not parts[i + 1].endswith(".py"):
                packages.setdefault(parts[i + 1], "/".join(parts[: i + 2]))
    return packages


def _flat_fix(rel: str, p: Place) -> str:
    fix = JS_FIX if rel.endswith((".js", ".mjs")) else PY_FIX
    if p.feature is None:
        return f"move into shared/{fix}"
    return f"move into {p.feature}/{fix}"


def _is_flat(stack: str, rel: str, p: Place) -> bool:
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


def _python_module(stack: str, rel: str) -> str:
    """Dotted module of a .py file; a package `__init__` keeps its `.__init__` suffix (F4).
    Dotted from the package folder: after `src/` (python) or after `scripts/` (plugin)."""
    parts = rel.split("/")
    if stack == "python" and len(parts) >= 2 and parts[0] == "src":
        mods = parts[1:-1] + [parts[-1][:-3]]
    elif stack == "plugin" and "scripts" in parts:
        i = parts.index("scripts")
        mods = parts[i + 1:-1] + [parts[-1][:-3]]
    else:
        mods = parts[:-1] + [parts[-1][:-3]]
    return ".".join(mods)


def check_tree(cfg) -> list[Violation]:
    out: list[Violation] = []
    py_reader = PythonImports()
    js_reader = JsImports()
    for app in cfg.apps:
        if app.stack not in ("plugin", "python"):
            continue
        rels = sorted(iter_files(cfg, app, EXTS))
        rel_set = set(rels)
        # Project-relative paths, for mirror/domain functions and Violation paths.
        proj_rels = [app.project_path(r) for r in rels]
        proj_set = set(proj_rels)
        packages = _packages(app.stack, rels)
        if app.stack == "plugin":
            # mirror picks a plugin's own package by project-relative prefix; module_place
            # accepts either form. `project_path` already handles app path ".".
            packages = {name: app.project_path(folder) for name, folder in packages.items()}
        # Package names from this walk (a folder under scripts/ with __init__.py):
        # a path under scripts/<dir> that is not one of them is not a package file.
        pkg_names = packages_of(rels)
        if app.stack == "plugin":
            pkg_names |= packages_of(proj_rels)
        # Stem -> project-relative sources, for the mirror fix suggestion.
        by_stem: dict[str, list[str]] = {}
        for prel in proj_rels:
            stem = prel.rsplit("/", 1)[-1]
            stem = stem[:-3] if stem.endswith(".py") else stem.rsplit(".", 1)[0]
            by_stem.setdefault(stem, []).append(prel)

        for rel, prel in zip(rels, proj_rels):
            p = place_of(rel, app.stack, pkg_names)
            # --- flat: a package file whose Place.layer is None (package-root files allowed).
            if p is not None and _is_flat(app.stack, rel, p):
                out.append(Violation("flat", prel, None,
                                     f"{p.feature or 'package'} file outside a layer folder",
                                     _flat_fix(rel, p)))
            text_path = cfg.root / prel
            try:
                text = text_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            # --- sections: one violation per divider line.
            for ln in divider.lines(text):
                out.append(Violation("sections", prel, ln,
                                     "section divider in a single-responsibility file",
                                     "split the file at each divider"))
            # --- layers: per forbidden import, one per (file, line, top-level/destination).
            if p is None:
                continue
            if rel.endswith(".py"):
                imports = py_reader.imports(text, _python_module(app.stack, rel))
                is_js = False
            else:
                imports = js_reader.imports(text, rel)
                is_js = True
            seen: set[tuple[int, str]] = set()
            for line, mod in imports:
                if is_js:
                    dst = None if (not mod or mod.startswith("node:")) else place_of(
                        mod if mod.endswith((".js", ".mjs")) else f"{mod}.js", app.stack, pkg_names)
                else:
                    dst = module_place(mod, packages, app.stack)
                problem = dependency.problem(p, mod, dst)
                if problem is None:
                    continue
                if is_js:
                    key = (line, dst.layer if dst is not None else mod.split("/", 1)[0].split(".", 1)[0])
                else:
                    key = (line, dst.layer if dst is not None else mod.split(".", 1)[0])
                if key in seen:
                    continue
                seen.add(key)
                out.append(Violation("layers", prel, line, problem,
                                     _layers_fix(p, dst, mod, is_js)))
        # --- mirror: a test file whose expected source does not exist.
        # domain.mirror expects app-relative paths for the python stack and
        # project-relative paths for plugin (it picks the plugin by prefix).
        for rel, prel in zip(rels, proj_rels):
            if not _is_test_file(rel):
                continue
            probe = prel if app.stack == "plugin" else rel
            expecteds = mirror.expected_sources(probe, app.stack, packages)
            if not expecteds:
                continue
            existing = proj_set if app.stack == "plugin" else rel_set
            if any(e in existing for e in expecteds):
                continue
            stem = _test_stem(rel)
            candidates = [s for s in by_stem.get(stem, []) if not _is_test_file(s)]
            fix = _mirror_fix(stem, candidates, app, packages)
            out.append(Violation("mirror", prel, None,
                                 f"test does not mirror an existing module (expected {', '.join(expecteds)})",
                                 fix))
    return out


def _mirror_fix(stem: str, candidates: list[str], app, packages: dict[str, str]) -> str:
    """One distinct existing source module of `stem` -> name its mirrored test; else generic."""
    distinct = sorted(set(candidates))
    if len(distinct) != 1:
        return "test one module per file"
    if app.stack == "plugin":
        return f"rename to {mirror.expected_test(distinct[0], app.stack, packages)}"
    src_app_rel = distinct[0]
    if app.path != "." and src_app_rel.startswith(app.path + "/"):
        src_app_rel = src_app_rel[len(app.path) + 1:]
    return "rename to " + app.project_path(mirror.expected_test(src_app_rel, app.stack, packages))


def _is_test_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name.startswith("test_") and name.endswith(".py") or name.endswith(".test.js") or name.endswith(".test.mjs")


def _test_stem(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1]
    if name.endswith(".test.mjs"):
        return name[: -len(".test.mjs")]
    if name.endswith(".test.js"):
        return name[: -len(".test.js")]
    if name.startswith("test_") and name.endswith(".py"):
        return name[len("test_"):-3]
    return name.rsplit(".", 1)[0]


def _layers_fix(src: Place, dst: Place | None, mod: str, is_js: bool) -> str:
    if dst is not None and dst.layer is not None:
        if src.layer in ("domain", "model"):
            return "depend on domain only; move I/O and cross-layer use behind ports"
        return f"depend on {src.layer}'s allowed layers (domain/ports), not {dst.layer}"
    top = mod.split("/", 1)[0].split(".", 1)[0] if is_js else mod.split(".", 1)[0]
    return f"move I/O ({top}) behind a port in ports.py, implemented in adapters/"
