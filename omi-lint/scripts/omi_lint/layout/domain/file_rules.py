"""Pure per-file layout and naming rules."""
from fnmatch import fnmatchcase

from ...shared.domain.violation import Violation
from ...shared.domain.migrations_home import in_migrations_home
from ...shared.domain.stacks import NEXT_APP, NEXT_FILES, TEST_DIRS


def in_migrations(rel: str, glob: str | None) -> bool:
    return bool(glob) and fnmatchcase(rel, glob.rstrip("/") + "/*")


def _layout(app, rules, rel: str) -> Violation | None:
    if rel.split("/", 1)[0] in TEST_DIRS or in_migrations_home(app, rel):
        return None
    if rel.endswith(".go") and app.layers is not None:
        folder = rel.split("/")[:-1]
        if any("/".join(folder[:i]) in app.layers.imports for i in range(1, len(folder) + 1)):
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


def path_violations(app, rules, rel: str, seen_dirs: set[str]) -> list[Violation]:
    """Return layout and naming violations for one app-relative path."""
    out: list[Violation] = []
    violation = _layout(app, rules, rel)
    if violation:
        out.append(violation)
    parts = rel.split("/")
    for i in range(len(parts)):
        is_file = i == len(parts) - 1
        bad_path = app.project_path("/".join(parts[: i + 1]))
        if not is_file and bad_path in seen_dirs:
            continue
        if not is_file:
            seen_dirs.add(bad_path)
        result = rules.names(parts, i, is_file)
        if result:
            problem, suggestion = result
            out.append(Violation("naming", bad_path, None, problem, f"rename to {suggestion}"))
    return out
