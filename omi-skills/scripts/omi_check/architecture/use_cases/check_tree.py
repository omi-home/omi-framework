"""check_tree: rules layers/flat/mirror/sections over each plugin/python app's tree."""
from pathlib import Path

from ...model import Violation
from ...walk import iter_files
from ..adapters.js_imports import JsImports
from ..adapters.python_imports import PythonImports
from ..domain import dependency, divider, mirror
from ..domain.place import Place, place_of, module_place

EXTS = (".py", ".js", ".mjs")
PY_FIX = "{domain,use_cases,adapters}/"
JS_FIX = "{model,use-cases,api,components}/"


def _packages(cfg, app, rels: list[str]) -> dict[str, str]:
    """Package name -> app-relative folder, for every folder (plugin) with `__init__.py`."""
    packages: dict[str, str] = {}
    folders = sorted({rel.rsplit("/", 1)[0] if "/" in rel else "" for rel in rels
                      if rel.rsplit("/", 1)[-1] == "__init__.py"})
    for folder in folders:
        parts = folder.split("/") if folder else []
        if app.stack == "python":
            # src/<pkg>/... (features/... below it): pkg is the folder under src/.
            if len(parts) >= 2 and parts[0] == "src" and "features" not in parts:
                packages.setdefault(parts[1], f"src/{parts[1]}")
            elif len(parts) >= 4 and parts[0] == "src" and parts[2] == "features":
                packages.setdefault(parts[1], f"src/{parts[1]}")
        else:
            # scripts/<pkg>/... directly under scripts/.
            if len(parts) >= 2 and parts[0] == "scripts" and not parts[1].endswith(".py"):
                packages.setdefault(parts[1], f"scripts/{parts[1]}")
    return packages


def _flat_fix(app, p: Place) -> str:
    fix = JS_FIX if p.layer in ("model", "use-cases", "api", "components") else PY_FIX
    if p.feature is None:
        return f"move into shared/{fix}" if p.package else f"move into {fix}"
    return f"move into {p.feature}/{fix}"


def _is_flat(app, rel: str, p: Place) -> bool:
    """A package code file with no layer. Package-root `__init__`/`__main__` are allowed, and
    `__init__.py` only marks a folder (feature/shared/entry/layer packages) — it carries no
    responsibility to move. Entry scripts run by path are not in a package (place is None)."""
    if p.layer is not None:
        return False
    name = rel.rsplit("/", 1)[-1]
    if name == "__init__.py":
        return False
    parts = rel.split("/")
    if app.stack == "plugin" and len(parts) == 3 and parts[0] == "scripts" and name == "__main__.py":
        return False
    if app.stack == "python" and len(parts) == 3 and parts[0] == "src" and name == "__main__.py":
        return False
    return True


def _python_module(rel: str, app, packages: dict[str, str]) -> str:
    """Dotted module of a .py file; a package `__init__` keeps its `.__init__` suffix (F4)."""
    parts = rel.split("/")
    if app.stack == "python":
        # src/<pkg>/... -> dotted from <pkg>.
        if len(parts) >= 2 and parts[0] == "src":
            mods = parts[1:-1] + [parts[-1][:-3]]
            return ".".join(mods)
        return ".".join(parts[:-1] + [parts[-1][:-3]])
    # plugin: scripts/<pkg>/... -> dotted from <pkg>.
    if len(parts) >= 3 and parts[0] == "scripts":
        mods = parts[1:-1] + [parts[-1][:-3]]
        return ".".join(mods)
    return ".".join(parts[:-1] + [parts[-1][:-3]])


def _js_module(rel: str, app) -> str:
    """Import-resolution base for a JS file: its folder path minus the plugin prefix is not
    needed — relative specifiers resolve against the file's own folder, so pass the file's
    app-relative path and let JsImports resolve `../x.js` against it."""
    return rel


def check_tree(cfg) -> list[Violation]:
    out: list[Violation] = []
    py_reader = PythonImports()
    js_reader = JsImports()
    for app in cfg.apps:
        if app.stack not in ("plugin", "python"):
            continue
        rels = sorted(iter_files(cfg, app, EXTS))
        # Project-relative paths, for mirror/domain functions and Violation paths.
        proj_rels = [app.project_path(r) for r in rels]
        proj_set = set(proj_rels)
        packages_app = _packages(cfg, app, rels)
        # packages for domain functions, in the form each domain function expects:
        # - plugin: project-relative folders (mirror picks a plugin's own package by prefix).
        # - python: app-relative `src/<pkg>` folders (mirror._pkg_folder matches `src/...`).
        if app.stack == "python":
            packages = dict(packages_app)
        else:
            packages = {name: (app.project_path(folder) if app.path != "." else folder)
                        for name, folder in packages_app.items()}
        # Stem -> project-relative sources, for the mirror fix suggestion.
        by_stem: dict[str, list[str]] = {}
        for prel in proj_rels:
            stem = prel.rsplit("/", 1)[-1]
            stem = stem[:-3] if stem.endswith(".py") else stem.rsplit(".", 1)[0]
            by_stem.setdefault(stem, []).append(prel)

        for rel, prel in zip(rels, proj_rels):
            p = place_of(rel, app.stack)
            # --- flat: a package file whose Place.layer is None (package-root files allowed).
            if p is not None and _is_flat(app, rel, p):
                out.append(Violation("flat", prel, None,
                                     f"{p.feature or 'package'} file outside a layer folder",
                                     _flat_fix(app, p)))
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
                module = _python_module(rel, app, packages)
                imports = py_reader.imports(text, module)
                is_js = False
            else:
                imports = js_reader.imports(text, _js_module(rel, app))
                is_js = True
            seen: set[tuple[int, str]] = set()
            for line, mod in imports:
                if is_js:
                    dst = _js_place(mod, p, app, packages, packages_app, rel)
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
            expected = mirror.expected_source(probe, app.stack, packages)
            if expected is None:
                continue
            exists = expected in proj_set if app.stack == "plugin" else (expected in set(rels))
            if exists:
                continue
            stem = _test_stem(rel)
            candidates = [s for s in by_stem.get(stem, []) if not _is_test_file(s)]
            # A single existing module of that stem -> name its mirrored test.
            fix = "test one module per file"
            distinct = sorted(set(candidates))
            if len(distinct) == 1:
                if app.stack == "plugin":
                    fix = f"rename to {mirror.expected_test(distinct[0], app.stack, packages)}"
                else:
                    src_app_rel = distinct[0]
                    if app.path != "." and src_app_rel.startswith(app.path + "/"):
                        src_app_rel = src_app_rel[len(app.path) + 1:]
                    fix = "rename to " + app.project_path(mirror.expected_test(src_app_rel, app.stack, packages))
            out.append(Violation("mirror", prel, None,
                                 f"test does not mirror an existing module (expected {expected})",
                                 fix))
    return out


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


def _js_place(mod: str, src: Place, app, packages: dict, packages_app: dict, rel: str) -> Place | None:
    """Place of a resolved JS import. Relative imports resolve to a path under the file's
    folder (app-relative, e.g. `scripts/pkg/web/items/model/item` or `web/items/model/item`
    for python); place_of on that path (with a `.js` suffix) gives the layer. Bare
    specifiers (node:*, fs, ...) have no place."""
    if not mod or mod.startswith("node:"):
        return None
    if mod.startswith("."):
        return None
    # Relative resolution already happened in JsImports against the file's folder, so a
    # resolved path containing the package/web structure places directly; anything else
    # is a bare specifier (returned as-is).
    candidate = mod if mod.endswith((".js", ".mjs")) else f"{mod}.js"
    placed = place_of(candidate, app.stack)
    if placed is not None:
        return placed
    # The resolved path may lack the `scripts/<pkg>/` prefix when the importing file is
    # passed app-relative without it — rebuild it from the importing file's place.
    return None


def _layers_fix(src: Place, dst: Place | None, mod: str, is_js: bool) -> str:
    if dst is not None and dst.layer is not None:
        if src.layer in ("domain", "model"):
            return f"depend on domain only; move I/O and cross-layer use behind ports"
        return f"depend on {src.layer}'s allowed layers (domain/ports), not {dst.layer}"
    top = mod.split("/", 1)[0].split(".", 1)[0] if is_js else mod.split(".", 1)[0]
    return f"move I/O ({top}) behind a port in ports.py, implemented in adapters/"
