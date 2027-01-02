"""Per-stack layout and naming rules (spec 6.5). Paths are app-relative POSIX."""
import re
from dataclasses import dataclass
from typing import Callable

TEST_DIRS = ("tests", "test", "e2e")

NEXT_FILES = {
    "page", "layout", "loading", "error", "not-found", "route", "template", "default",
    "global-error", "opengraph-image", "twitter-image", "icon", "apple-icon",
    "sitemap", "robots", "manifest",
}
NEXT_APP = re.compile(r"^(src/)?app/")
SHADCN_UI = re.compile(r"^(src/)?components/ui$")  # the shadcn CLI writes kebab-case files here

SNAKE = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")
GO_PKG = re.compile(r"^[a-z][a-z0-9]*$")
GO_CMD = re.compile(r"^[a-z][a-z0-9-]*$")
PY_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
PASCAL_DOTTED = re.compile(r"^[A-Z][A-Za-z0-9]*(\.[A-Z][A-Za-z0-9]*)*$")
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ROUTE_SEGMENT = re.compile(
    r"^(\[{1,2}(\.\.\.)?[A-Za-z0-9_-]+\]{1,2}|\([a-z0-9-]+\)|@[a-z0-9-]+|_[a-z0-9-]+)$"
)
COMPONENT = re.compile(r"^([A-Z][A-Za-z0-9]*|use[A-Z][A-Za-z0-9]*|index|main)$")
MODULE = re.compile(r"^[a-z][A-Za-z0-9]*([.-][a-z][A-Za-z0-9]*)*$")
FILE_SUFFIXES = {"test", "spec", "stories", "d"}


def words(name: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+", name)]


def to_snake(name: str) -> str:
    return "_".join(words(name))


def to_kebab(name: str) -> str:
    return "-".join(words(name))


def to_pascal(name: str) -> str:
    return "".join(w.capitalize() for w in words(name))


# A name check returns None when fine, else (problem, suggested name).
NameCheck = Callable[[list[str], int, bool], tuple[str, str] | None]


def _split(name: str, ext_dot: bool) -> tuple[str, str]:
    if not ext_dot or "." not in name:
        return name, ""
    i = name.rindex(".")
    return name[:i], name[i:]


def go_names(parts, i, is_file):
    name = parts[i]
    if is_file:
        stem, ext = _split(name, True)
        if stem.endswith(".sql") and ext == ".go":
            stem = stem[:-4]  # sqlc writes <queries>.sql.go
        if not SNAKE.match(stem):
            return f"'{name}' is not snake_case (Go file)", to_snake(stem) + ext
        return None
    rx = GO_CMD if i >= 1 and parts[0] == "cmd" else GO_PKG
    if not rx.match(name):
        return f"folder '{name}' is not a Go package name (lowercase, no _ )", to_snake(name).replace("_", "")
    return None


def python_names(parts, i, is_file):
    name = parts[i]
    stem, ext = _split(name, is_file)
    if not PY_NAME.match(stem):
        return f"'{name}' is not snake_case (PEP 8)", to_snake(stem) + ext
    return None


def dotnet_names(parts, i, is_file):
    if i == 0 and not is_file:
        return None  # src/ and tests/ are lowercase by .NET convention
    name = parts[i]
    stem, ext = _split(name, is_file)
    if not PASCAL_DOTTED.match(stem):
        fixed = ".".join(to_pascal(p) for p in stem.split("."))
        return f"'{name}' is not PascalCase (.NET)", fixed + ext
    return None


def web_names(parts, i, is_file):
    if parts[0] == "public" and i > 0:
        return None
    name = parts[i]
    in_app = NEXT_APP.match("/".join(parts[: i + 1]) + "/") is not None and parts[i] != "app"
    if not is_file:
        if KEBAB.match(name) or (in_app and ROUTE_SEGMENT.match(name)):
            return None
        return f"folder '{name}' is not kebab-case", to_kebab(name)
    stem, ext = _split(name, True)
    base, *suffixes = stem.split(".")
    if in_app and base in NEXT_FILES:
        return None
    if SHADCN_UI.match("/".join(parts[:i])) and KEBAB.match(stem):
        return None  # renaming would break `npx shadcn add` updates and imports
    if ext in (".tsx", ".jsx"):
        if COMPONENT.match(base) and set(suffixes) <= FILE_SUFFIXES:
            return None
        return f"'{name}' is not a PascalCase component (or useHook)", ".".join([to_pascal(base), *suffixes]) + ext
    if MODULE.match(stem):
        return None
    return f"'{name}' is not camelCase or kebab-case", to_kebab(stem) + ext


def typescript_names(parts, i, is_file):
    name = parts[i]
    if not is_file:
        if KEBAB.match(name):
            return None
        return f"folder '{name}' is not kebab-case", to_kebab(name)
    stem, ext = _split(name, True)
    if MODULE.match(stem):
        return None
    return f"'{name}' is not camelCase or kebab-case", to_kebab(stem) + ext


def plugin_names(parts, i, is_file):
    """A plugin repo keeps kebab-case folders (omi-board/); .py files must be snake_case,
    except entry scripts run by path and never imported (scripts/omi-check.py)."""
    name = parts[i]
    if not (is_file and name.endswith(".py")) or KEBAB.match(name[:-3]):
        return None
    return python_names(parts, i, True)


@dataclass(frozen=True)
class StackRules:
    exts: tuple[str, ...]
    allowed: tuple[re.Pattern, ...]
    fix: str
    names: NameCheck
    next_app: bool = False
    db_project: bool = False  # checked by dbproject.py, not by the feature layout rules


def _rx(*patterns: str) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(p) for p in patterns)


WEB_EXTS = (".ts", ".tsx", ".js", ".jsx")
CONFIG_FILE = r"^[^/]+\.config\.(ts|js|mjs|cjs)$"

STACKS: dict[str, StackRules] = {
    "go": StackRules(
        (".go",),
        _rx(r"^cmd/[^/]+/.+", r"^internal/[^/]+/.+"),
        "move into internal/<feature>/ or internal/platform/",
        go_names,
    ),
    "python": StackRules(
        (".py",),
        _rx(r"^src/[a-z_][a-z0-9_]*/(features/[^/]+/.+|features/__init__\.py|shared/.+|entry/.+"
            r"|(__init__|__main__|main|app|config)\.py)$",
            r"^alembic/env\.py$", r"^conftest\.py$"),
        "move into src/<pkg>/features/<feature>/, src/<pkg>/shared/ or src/<pkg>/entry/",
        python_names,
    ),
    "dotnet": StackRules(
        (".cs",),
        _rx(r"^src/[^/]+/(Features/[^/]+/.+|Shared/.+|Properties/.+|Program\.cs)$"),
        "move into src/<App>/Features/<Feature>/ or src/<App>/Shared/",
        dotnet_names,
    ),
    "react": StackRules(
        WEB_EXTS,
        _rx(r"^src/(features/[^/]+/.+|shared/.+|components/ui/.+|(main|App|index)(\.(test|spec))?\.(t|j)sx?"
            r"|vite-env\.d\.ts)$", CONFIG_FILE, r"^public/.+"),
        "move into src/features/<feature>/ or src/shared/",
        web_names,
    ),
    "nextjs": StackRules(
        WEB_EXTS,
        _rx(r"^(src/)?(features/[^/]+/.+|shared/.+|components/ui/.+"
            r"|(middleware|proxy|instrumentation)(\.(test|spec))?\.(ts|js))$",
            CONFIG_FILE, r"^next-env\.d\.ts$", r"^public/.+"),
        "move into features/<feature>/ or shared/",
        web_names,
        next_app=True,
    ),
    "typescript": StackRules(
        WEB_EXTS,
        _rx(r"^src/features/[^/]+/.+", r"^src/shared/.+", r"^src/entry/.+",
            CONFIG_FILE, r"^[^/]+\.d\.ts$", r"^src/[^/]+\.d\.ts$"),
        "move into src/features/<feature>/, src/shared/ or src/entry/",
        typescript_names,
    ),
    "plugin": StackRules((".py",), _rx(r".+"), "", plugin_names),  # a Claude Code plugin repo: no layout rule
    "database": StackRules(
        (".sql",),
        (),
        "move into <schema>/<Type>/<Name>.sql",
        lambda parts, i, is_file: None,
        db_project=True,
    ),
}

NO_SCAFFOLD = ("plugin",)  # no skeleton to copy: a plugin repo has no fixed layout

# Database projects (spec 6.9): <schema>/<type folder>/<name>.sql, plus free top-level folders.
# shortcut: PostgreSQL only; SQL Server projects (SDK-style .sqlproj) were built and removed
# in 0.4.0 (git history), add them back when a user needs them.
DB_PROJECT_ENGINES = ("postgres",)
DB_FOLDERS = ("tables", "views", "functions", "procedures", "types", "sequences")
DB_FREE_FOLDERS = ("security", "scripts")

DEFAULT_MIGRATIONS = {"go": "migrations", "python": "alembic/versions", "dotnet": "src/*/Migrations"}
