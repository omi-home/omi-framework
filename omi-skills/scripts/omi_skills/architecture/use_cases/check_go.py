"""check_go: rules flat/layers/mirror/sections over each go app's tree."""
from omi_skills.shared.domain.violation import Violation
from omi_skills.shared.ports import FileSource
from ..domain import divider
from ..domain.go_dependency import go_fix, go_problem
from ..domain.go_layout import go_flat_fix, go_place, go_test_source
from ..ports import GoReader


def _module(cfg, app, files: FileSource, reader: GoReader) -> str | None:
    try:
        return reader.module(files.read(cfg.root / app.project_path("go.mod")))
    except OSError:
        return None


def _app_path(module: str, package: str) -> str | None:
    """App-relative folder of a package of this module, None for any other package."""
    if package == module:
        return ""
    return package[len(module) + 1:] if package.startswith(module + "/") else None


def check_go(cfg, files: FileSource, reader: GoReader) -> list[Violation]:
    out: list[Violation] = []
    for app in cfg.apps:
        if app.stack != "go":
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
                problem = go_problem(src, package, dst)
                if problem is None or (line, package) in seen:
                    continue
                seen.add((line, package))
                out.append(Violation("layers", prel, line, problem, go_fix(src, dst)))
    return out
