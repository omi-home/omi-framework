"""Rules 1-2 of spec 6.7: files outside the feature layout, names in the wrong case."""
from fnmatch import fnmatchcase

from .model import Violation
from .stacks import NEXT_APP, NEXT_FILES, STACKS, TEST_DIRS


def in_migrations(rel: str, glob: str | None) -> bool:
    return bool(glob) and fnmatchcase(rel, glob.rstrip("/") + "/*")


def _layout(app, rules, rel: str) -> Violation | None:
    if rel.split("/", 1)[0] in TEST_DIRS:
        return None
    project_path = app.project_path(rel)
    if rules.next_app and NEXT_APP.match(rel):
        stem = rel.rsplit("/", 1)[-1].split(".", 1)[0]
        if stem in NEXT_FILES:
            return None
        return Violation("layout", project_path, None,
                         "app/ holds routes and layouts only", rules.fix)
    if any(rx.match(rel) for rx in rules.allowed):
        return None
    return Violation("layout", project_path, None, "outside the feature layout", rules.fix)


def check_layout(cfg) -> list[Violation]:
    from .walk import iter_files

    out: list[Violation] = []
    seen_dirs: set[str] = set()
    for app in cfg.apps:
        rules = STACKS[app.stack]
        if rules.db_project:
            continue
        for rel in iter_files(cfg, app, rules.exts):
            if in_migrations(rel, app.migrations):
                continue
            v = _layout(app, rules, rel)
            if v:
                out.append(v)
            parts = rel.split("/")
            for i in range(len(parts)):
                is_file = i == len(parts) - 1
                bad_path = app.project_path("/".join(parts[: i + 1]))
                if not is_file and bad_path in seen_dirs:
                    continue
                if not is_file:
                    seen_dirs.add(bad_path)
                res = rules.names(parts, i, is_file)
                if res:
                    problem, suggestion = res
                    out.append(Violation("naming", bad_path, None, problem, f"rename to {suggestion}"))
    return out
