"""ProjectTree: walk a project without entering dependency, build or hidden folders."""
import json
import os
import re
from pathlib import Path

from omi_skills.shared.adapters.file_walk import IGNORED_DIRS
from omi_skills.shared.domain.stacks import DEFAULT_MIGRATIONS

from ..domain.stack_detection import FEATURE_EXCLUDED, FEATURE_FOLDERS, MAX_DEPTH, PLACEHOLDER_FILES

SKIP_DIRS = IGNORED_DIRS | {".claude", ".idea", ".vscode"}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="ignore")
    except OSError:
        return ""


def _walk_dirs(root: Path):
    """Yield (project-relative POSIX path, Path, file names) down to MAX_DEPTH."""
    stack = [(root, "", 0)]
    while stack:
        here, rel, depth = stack.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        yield rel or ".", here, {e.name for e in entries if e.is_file()}
        if depth < MAX_DEPTH:
            for e in sorted(entries, key=lambda e: e.name, reverse=True):
                if e.is_dir(follow_symlinks=False) and e.name not in SKIP_DIRS and not e.name.startswith("."):
                    stack.append((Path(e.path), f"{rel}/{e.name}" if rel else e.name, depth + 1))


def _walk(here: Path):
    """os.walk below `here` that never enters dependency, build or hidden folders.
    Yields (POSIX path relative to `here`, folder names, file names)."""
    for dirpath, dirs, files in os.walk(here):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        rel = Path(dirpath).relative_to(here).as_posix()
        yield ("" if rel == "." else rel), dirs, files


def _package(here: Path) -> dict | None:
    try:
        pkg = json.loads(_read(here / "package.json") or "{}")
    except json.JSONDecodeError:
        return None
    return pkg if isinstance(pkg, dict) else None


def _dependency_text(here: Path, files: set[str]) -> str:
    names = [f for f in files if f in ("go.mod", "pyproject.toml", "requirements.txt", "setup.py", "Pipfile")
             or f.endswith(".csproj")]
    text = "".join(_read(here / f) for f in names)
    if any(f.endswith(".sln") for f in files):  # projects of a solution sit in subfolders
        text += "".join(_read(Path(here, rel, f)) for rel, _, names in _walk(here) for f in names
                        if f.endswith(".csproj"))
    return text


def _migrations(here: Path, stack: str) -> tuple[str | None, str]:
    """None when the default applies or nothing was found; a glob when the project uses another folder."""
    default = DEFAULT_MIGRATIONS.get(stack)
    if default and list(here.glob(default)):
        return None, ""
    names = {"go": ("migrations",), "python": ("versions", "migrations"), "dotnet": ("Migrations",)}[stack]
    found = {f"{rel}/{d}" if rel else d for rel, dirs, _ in _walk(here) for d in dirs if d in names}
    # migrations/versions (Alembic, Flask-Migrate): keep the deepest folder, not its parent too.
    hits = sorted(h for h in found if not any(o.startswith(h + "/") for o in found))
    if len(hits) == 1:
        return hits[0], ""
    if len(hits) > 1:
        return None, f"several migration folders ({', '.join(hits)}); set 'migrations' by hand"
    return None, "no migrations folder found"


def _has_tests(here: Path, stack: str) -> bool:
    test = {"go": lambda f: f.endswith("_test.go"),
            "python": lambda f: f.startswith("test_") and f.endswith(".py"),
            "dotnet": lambda f: f.endswith("Tests.csproj")}[stack]
    return any(test(f) for _, _, files in _walk(here) for f in files)


def _makefile_test(root: Path) -> bool:
    return any(re.search(r"(?m)^test\s*:(?!=)", _read(root / n)) for n in ("Makefile", "makefile", "GNUmakefile"))


def _database_project(rel: str, here: Path) -> str | None:
    """'postgres' for database/<name>/ holding */tables/*.sql."""
    if not (rel.startswith("database/") and rel.count("/") == 1):
        return None
    # Exact names: a Windows glob would take a SQL Server project's `dbo/Tables/` for `tables/`.
    for schema in os.scandir(here):
        tables = Path(schema.path) / "tables"
        if schema.is_dir() and tables.is_dir() and "tables" in os.listdir(schema.path):
            if any(f.endswith(".sql") for f in os.listdir(tables)):
                return "postgres"
    return None


def _has_features(here: Path, stack: str) -> bool:
    """True when a feature folder of the stack holds a file besides the placeholders."""
    skip = FEATURE_EXCLUDED.get(stack, set())
    for pattern in FEATURE_FOLDERS.get(stack, ()):
        for folder in here.glob(pattern):
            if folder.is_dir() and folder.name not in skip and any(
                    f.is_file() and f.name not in PLACEHOLDER_FILES
                    and not SKIP_DIRS.intersection(f.relative_to(folder).parts) for f in folder.rglob("*")):
                return True
    return False


class ProjectTree:
    def walk_dirs(self, root):
        yield from _walk_dirs(root)

    def is_dir(self, path) -> bool:
        return path.is_dir()

    def exists(self, path) -> bool:
        return path.exists()

    def package(self, here) -> dict | None:
        return _package(here)

    def dependency_text(self, here, files) -> str:
        return _dependency_text(here, files)

    def migrations(self, here, stack) -> tuple[str | None, str]:
        return _migrations(here, stack)

    def has_tests(self, here, stack) -> bool:
        return _has_tests(here, stack)

    def makefile_test(self, root) -> bool:
        return _makefile_test(root)

    def database_project(self, rel, here) -> str | None:
        return _database_project(rel, here)

    def has_features(self, here, stack) -> bool:
        return _has_features(here, stack)
