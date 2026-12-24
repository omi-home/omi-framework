"""check_go: rules flat/layers/mirror/sections over each go app's tree."""
from omi_skills.shared.domain.violation import Violation
from omi_skills.shared.ports import FileSource
from ..domain import divider
from ..domain.go_dependency import go_fix, go_problem
from ..domain.go_layout import go_flat_fix, go_place, go_test_source
from ..domain.go_layers import flat_fix, layer_of, problem
from ..ports import GoReader


def _folders(app_path: str):
    """The app's folder and its ancestors up to the project root, nearest first."""
    folder = app_path
    while True:
        yield folder
        if folder == ".":
            return
        folder = folder.rsplit("/", 1)[0] if "/" in folder else "."


def _module(cfg, app, files: FileSource, reader: GoReader) -> str | None:
    """Import path of the app's folder: the module of the nearest go.mod up to the project root,
    plus the app's path below that go.mod's folder. The nearest file decides: no module there,
    no import is resolved. None when there is no go.mod in that range."""
    for folder in _folders(app.path):
        rel = "go.mod" if folder == "." else f"{folder}/go.mod"
        try:
            module = reader.module(files.read(cfg.root / rel))
        except OSError:
            continue
        below = app.path if folder == "." else app.path[len(folder) + 1:]
        if module is None:
            return None
        return module if below in ("", ".") else f"{module}/{below}"
    return None


def _app_path(base: str, package: str) -> str | None:
    """App-relative folder of a package under the app's import path, None for any other package."""
    if package == base:
        return ""
    return package[len(base) + 1:] if package.startswith(base + "/") else None


def check_go(cfg, files: FileSource, reader: GoReader, declared_only: bool = False) -> list[Violation]:
    out: list[Violation] = []
    for app in cfg.apps:
        if app.stack != "go":
            continue
        if declared_only and app.layers is None:
            continue
        rels = files.files(cfg, app, (".go",))
        rel_set = set(rels)
        module = _module(cfg, app, files, reader)
        for rel in rels:
            prel = app.project_path(rel)
            try:
                text = files.read(cfg.root / prel)
            except OSError:
                continue
            if reader.generated(text):
                continue
            is_test = rel.endswith("_test.go")
            for ln in divider.lines(text):
                out.append(Violation("sections", prel, ln,
                                     "section divider in a single-responsibility file",
                                     "split the file at each divider"))
            if is_test:
                source = go_test_source(rel)
                if source is not None and source not in rel_set:
                    out.append(Violation("mirror", prel, None,
                                         f"test does not mirror an existing file (expected {source})",
                                         f"put the test beside its source, or add {source}"))
                continue
            if app.layers is not None:
                fix = flat_fix(app.layers, rel)
                if fix is not None:
                    out.append(Violation("flat", prel, None,
                                         "Go file outside a declared layer folder", fix))
                src_layer = layer_of(app.layers, rel)
                is_cmd = rel.startswith("cmd/")
                if src_layer is None and not is_cmd:
                    continue
                seen: set[tuple[int, str]] = set()
                for line, package in reader.imports(text):
                    folder = _app_path(module, package) if module is not None else None
                    if is_cmd:
                        continue
                    found = problem(app.layers, src_layer, package, folder)
                    if found is None or (line, package) in seen:
                        continue
                    seen.add((line, package))
                    out.append(Violation("layers", prel, line, found[0], found[1]))
                continue
            fix = go_flat_fix(rel)
            if fix is not None:
                out.append(Violation("flat", prel, None, "Go file outside a layer folder", fix))
            src = go_place(rel)
            if src is None:
                continue
            seen: set[tuple[int, str]] = set()
            for line, package in reader.imports(text):
                folder = _app_path(module, package) if module is not None else None
                dst = go_place(folder) if folder is not None else None
                if folder is not None and dst is None:
                    continue  # this module, outside cmd/ and internal/
                problem_text = go_problem(src, package, dst)
                if problem_text is None or (line, package) in seen:
                    continue
                seen.add((line, package))
                out.append(Violation("layers", prel, line, problem_text, go_fix(src, dst)))
    return out
