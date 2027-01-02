"""check_web: rules flat/layers/mirror/sections over each react, nextjs and typescript app's tree."""
import re

from omi_lint.shared.domain.stacks import WEB_EXTS
from omi_lint.shared.domain.violation import Violation
from omi_lint.shared.ports import FileSource
from ..domain import divider
from ..domain.typescript_dependency import typescript_fetch_problem, typescript_fix, typescript_problem
from ..domain.typescript_layout import typescript_flat_fix, typescript_place
from ..domain.web_dependency import fetch_problem, web_fix, web_problem
from ..domain.web_layout import web_flat_fix, web_place, web_test_sources
from ..ports import WebReader

# stack -> place, flat fix, import problem, fetch problem, fix of a problem
_WEB = (web_place, web_flat_fix, web_problem, fetch_problem, web_fix)
_RULES = {
    "react": _WEB,
    "nextjs": _WEB,
    "typescript": (typescript_place, typescript_flat_fix, typescript_problem, typescript_fetch_problem,
                   typescript_fix),
}
_TEST = re.compile(r"\.(test|spec)\.[a-z]+$")
_STORIES = re.compile(r"\.stories\.[a-z]+$")


def _tsconfig(cfg, app, files: FileSource) -> str | None:
    try:
        return files.read(cfg.root / app.project_path("tsconfig.json"))
    except OSError:
        return None


def check_web(cfg, files: FileSource, reader: WebReader) -> list[Violation]:
    out: list[Violation] = []
    for app in cfg.apps:
        if app.stack not in _RULES:
            continue
        place_of, flat_fix_of, import_problem, fetch_problem_of, fix_of = _RULES[app.stack]
        rels = files.files(cfg, app, WEB_EXTS)
        rel_set = set(rels)
        aliases = reader.aliases(_tsconfig(cfg, app, files), any(r.startswith("src/") for r in rels))
        for rel in rels:
            if rel.startswith("public/"):
                continue   # static files of a web app: the stack's layout and naming rules leave them alone
            prel = app.project_path(rel)
            try:
                text = files.read(cfg.root / prel)
            except OSError:
                continue
            for ln in divider.lines(text):
                out.append(Violation("sections", prel, ln,
                                     "section divider in a single-responsibility file",
                                     "split the file at each divider"))
            name = rel.rsplit("/", 1)[-1]
            sources = web_test_sources(rel)
            is_test = bool(_TEST.search(name)) or "__tests__" in rel.split("/")
            if sources and not any(s in rel_set for s in sources):
                base = sources[0].rsplit(".", 1)[0]
                exts = ", ".join(f"{base}{e}" for e in WEB_EXTS)
                out.append(Violation("mirror", prel, None,
                                     f"test does not mirror an existing file (expected one of {exts})",
                                     f"put the test beside its source, or add {base}.ts(x)"))
            if is_test:
                continue
            fix = flat_fix_of(rel, app.stack)
            if fix is not None:
                out.append(Violation("flat", prel, None, "file outside a layer folder", fix))
            if _STORIES.search(name):
                continue
            src = place_of(rel, app.stack)
            if src is None:
                continue
            seen: set[tuple[int, str]] = set()
            for line, spec in reader.imports(text, rel, aliases):
                # a folder or `/index` import is placed by its folder
                dst = place_of(spec.removesuffix("/index"), app.stack)
                problem = import_problem(src, spec, dst)
                if problem is None or (line, spec) in seen:
                    continue
                seen.add((line, spec))
                out.append(Violation("layers", prel, line, problem, fix_of(src, dst)))
            problem = fetch_problem_of(src)
            if problem is not None:
                for line in reader.fetch_calls(text):
                    out.append(Violation("layers", prel, line, problem, fix_of(src, None)))
    return out
