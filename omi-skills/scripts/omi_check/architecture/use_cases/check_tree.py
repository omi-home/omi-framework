"""check_tree: rules layers/flat/mirror/sections/ports over each plugin/python app's tree."""
from omi_skills.shared.domain.violation import Violation
from omi_skills.shared.ports import FileSource
from ..domain import dependency, divider, mirror, port_use
from ..domain.layout import (
    flat_fix, is_flat, is_test_file, layers_fix, mirror_fix, packages, test_stem,
)
from ..domain.place import place_of, module_place, packages_of
from ..ports import ImportReader

EXTS = (".py", ".js", ".mjs")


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


def check_tree(cfg, files: FileSource, py_reader: ImportReader,
               js_reader: ImportReader) -> list[Violation]:
    out: list[Violation] = []
    for app in cfg.apps:
        if app.stack not in ("plugin", "python"):
            continue
        proj_rels = [p for p in files.files(cfg, app, EXTS)]
        # App-relative paths are derived by stripping the app's project prefix.
        prefix = "" if app.path == "." else app.path + "/"
        rels = [p[len(prefix):] if prefix and p.startswith(prefix) else p for p in proj_rels]
        rel_set = set(rels)
        proj_set = set(proj_rels)
        pkg_map = packages(app.stack, rels)
        if app.stack == "plugin":
            # mirror picks a plugin's own package by project-relative prefix; module_place
            # accepts either form. `project_path` already handles app path ".".
            pkg_map = {name: app.project_path(folder) for name, folder in pkg_map.items()}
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
            # flat: a package file whose Place.layer is None (package-root files allowed).
            if p is not None and is_flat(app.stack, rel, p):
                out.append(Violation("flat", prel, None,
                                     f"{p.feature or 'package'} file outside a layer folder",
                                     flat_fix(rel, p)))
            try:
                text = files.read(cfg.root / prel)
            except OSError:
                continue
            # sections: one violation per divider line.
            for ln in divider.lines(text):
                out.append(Violation("sections", prel, ln,
                                     "section divider in a single-responsibility file",
                                     "split the file at each divider"))
            # layers: per forbidden import, one per (file, line, top-level/destination).
            if p is None:
                continue
            if rel.endswith(".py"):
                imports = py_reader.imports(text, _python_module(app.stack, rel))
                is_js = False
            else:
                imports = js_reader.imports(text, rel)
                is_js = True
            seen: set[tuple[int, str]] = set()
            seen_io: set[tuple[int, str]] = set()
            for line, mod in imports:
                if is_js:
                    dst = None if (not mod or mod.startswith("node:")) else place_of(
                        mod if mod.endswith((".js", ".mjs")) else f"{mod}.js", app.stack, pkg_names)
                else:
                    dst = module_place(mod, pkg_map, app.stack)
                problem = dependency.problem(p, mod, dst)
                if problem is None and not is_js:
                    src_module = _python_module(app.stack, rel)
                    problem = dependency.private_import_problem(p, src_module, mod, dst)
                    if problem is not None:
                        name = mod.rsplit(".", 1)[-1]
                        out.append(Violation("layers", prel, line, problem,
                                             f"make {name} public, or move it to the feature's domain/"))
                        continue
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
                                     layers_fix(p, dst, mod, is_js)))
            reader = js_reader if is_js else py_reader
            for call in reader.io_calls(text):
                problem = dependency.io_call_problem(p, call)
                if problem is not None and (call.line, call.name) not in seen_io:
                    seen_io.add((call.line, call.name))
                    out.append(Violation("layers", prel, call.line, problem,
                                         "move the file access behind a port"))
        # ports: a Protocol method of a feature's ports.py no use case of that feature names.
        features = {(p.package, p.feature) for p in [place_of(r, app.stack, pkg_names) for r in rels]
                    if p is not None and p.layer == "use_cases" and p.feature is not None}
        for rel, prel in zip(rels, proj_rels):
            p = place_of(rel, app.stack, pkg_names)
            if p is None or p.layer != "ports" or p.feature is None \
                    or (p.package, p.feature) not in features or not rel.endswith(".py"):
                continue
            used: set[str] = set()
            for u_rel, u_prel in zip(rels, proj_rels):
                up = place_of(u_rel, app.stack, pkg_names)
                if up is None or up.package != p.package or up.feature != p.feature \
                        or up.layer != "use_cases" or not u_rel.endswith(".py"):
                    continue
                try:
                    used |= py_reader.attribute_names(files.read(cfg.root / u_prel))
                except OSError:
                    continue
            try:
                methods = py_reader.protocol_methods(files.read(cfg.root / prel))
            except OSError:
                continue
            for ln, cls, meth in port_use.unused_methods(methods, used):
                out.append(Violation("ports", prel, ln,
                                     f"{cls}.{meth} is called by no use case of {p.feature}",
                                     "remove it from the Protocol; keep it on the adapter"))
        # mirror: a test file whose expected source does not exist.
        # domain.mirror expects app-relative paths for the python stack and
        # project-relative paths for plugin (it picks the plugin by prefix).
        for rel, prel in zip(rels, proj_rels):
            if not is_test_file(rel):
                continue
            probe = prel if app.stack == "plugin" else rel
            expecteds = mirror.expected_sources(probe, app.stack, pkg_map)
            if not expecteds:
                continue
            existing = proj_set if app.stack == "plugin" else rel_set
            if any(e in existing for e in expecteds):
                continue
            stem = test_stem(rel)
            candidates = [s for s in by_stem.get(stem, []) if not is_test_file(s)]
            fix = mirror_fix(stem, candidates, app, pkg_map, prel)
            out.append(Violation("mirror", prel, None,
                                 f"test does not mirror an existing module (expected {', '.join(expecteds)})",
                                 fix))
    return out
