"""check_tree: rules layers/flat/mirror/sections/ports over each plugin/python app's tree."""
from omi_skills.shared.domain.violation import Violation
from omi_skills.shared.ports import FileSource
from ..domain import dependency, divider, mirror, port_use
from ..domain.layout import (
    CODE_SUFFIXES, MISNAMED_FIX, flat_fix, is_flat, is_test_file, is_wrapper_file, layers_fix, mirror_fix, misnamed_test,
    packages, test_stem, wrapper_fix,
)
from ..domain.place import place_of, module_place, packages_of
from ..ports import ImportReader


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
        rels = files.files(cfg, app, CODE_SUFFIXES)
        rel_set = set(rels)
        proj_rels = [app.project_path(rel) for rel in rels]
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
        use_attributes: dict[tuple[str, str], set[str]] = {}

        for rel, prel in zip(rels, proj_rels):
            if misnamed_test(rel):
                out.append(Violation("mirror", prel, None, "source file named like a test",
                                     MISNAMED_FIX))
                continue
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
            # flat: a script directly in scripts/ is only a wrapper of an entry module.
            if cfg.architecture and app.stack == "plugin" and is_wrapper_file(prel):
                defs = py_reader.definitions(text)
                if defs:
                    out.append(Violation("flat", prel, defs[0][0],
                                         f"script in scripts/ holds code: {defs[0][1]}",
                                         wrapper_fix()))
            # sections: one violation per divider line.
            for ln in divider.lines(text):
                out.append(Violation("sections", prel, ln,
                                     "section divider in a single-responsibility file",
                                     "split the file at each divider"))
            # layers: per forbidden import, one per (file, line, top-level/destination).
            if p is None:
                continue
            if p.layer == "use_cases" and p.feature is not None:
                attrs = use_attributes.setdefault((p.package, p.feature), set())
                if rel.endswith(".py"):
                    attrs.update(py_reader.attribute_names(text))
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
                                         "move the file access behind a port; if the object is a port, "
                                         "annotate the parameter with its type from ports.py"))
        # ports: a Protocol method of a feature's ports.py no use case of that feature names.
        for rel, prel in zip(rels, proj_rels):
            p = place_of(rel, app.stack, pkg_names)
            if p is None or p.layer != "ports" or p.feature is None \
                    or (p.package, p.feature) not in use_attributes or not rel.endswith(".py"):
                continue
            used = use_attributes[(p.package, p.feature)]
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
            if not is_test_file(rel) or misnamed_test(rel):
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
