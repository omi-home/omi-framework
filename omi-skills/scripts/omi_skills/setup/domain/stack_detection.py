"""Pure stack and database decisions over file names and texts."""
import re

BACKENDS = ("go", "python", "dotnet")
NO_STACK_WEB = ("vue", "svelte", "@angular/core", "solid-js", "astro", "nuxt")
DB_PATTERNS = {
    "postgres": re.compile(r"(?i)jackc/pgx|lib/pq|psycopg|asyncpg|npgsql"),
    "mssql": re.compile(r"(?i)go-mssqldb|pyodbc|pymssql|\bmssql\b|Microsoft\.Data\.SqlClient|EntityFrameworkCore\.SqlServer"),
}
# Run inside the app folder; SessionStart prefixes `cd <app> && `.
TEST_COMMANDS = {"go": "go test ./...", "python": "python3 -m pytest -n 10 --dist worksteal -q -p no:cacheprovider",
                 "dotnet": "dotnet test"}
MAX_DEPTH = 4
TOOLS_REASON = "a package.json of tools, with the apps below it"
APP_FILES = ("package.json", "go.mod", "pyproject.toml", "setup.py", "requirements.txt")
# Folders (globs relative to the app) that hold one feature each; the architecture rules start from them.
FEATURE_FOLDERS = {"go": ("internal/*",), "python": ("src/*/features/*",), "react": ("src/features/*",),
                   "nextjs": ("features/*", "src/features/*"), "typescript": ("src/features/*",),
                   "dotnet": ("src/*/Features/*", "Features/*")}
FEATURE_EXCLUDED = {"go": {"platform"}}
PLACEHOLDER_FILES = (".gitkeep", "__init__.py")


def _deps(pkg: dict) -> dict:
    out = {}
    for key in ("dependencies", "devDependencies"):
        if isinstance(pkg.get(key), dict):
            out.update(pkg[key])
    return out


def _web_stack(files: set[str], package: dict | None) -> tuple[str | None, str]:
    if "package.json" not in files:
        return None, ""
    if package is None:
        return None, "package.json is not a valid JSON object"
    deps = _deps(package)
    if "next" in deps:
        return "nextjs", ""
    if "react" in deps:
        return "react", ""
    if package.get("workspaces") or "pnpm-workspace.yaml" in files:
        return None, "the root of a package workspace, not an app"
    if deps.keys() & set(NO_STACK_WEB):
        return None, "package.json of a web framework that has no stack"
    if "typescript" in deps or "tsconfig.json" in files:
        return "typescript", ""
    return None, "package.json without react or next"


def _package_of_tools(package: dict | None, has_src: bool, has_app_below: bool) -> bool:
    return (isinstance(package, dict) and not package.get("dependencies")
            and not has_src and has_app_below)


def _has_app_file(files: set[str]) -> bool:
    return bool(files & set(APP_FILES)) or any(f.endswith((".csproj", ".sln")) for f in files)


def _stack_of(files: set[str], package: dict | None, has_src: bool,
              has_app_below: bool = False) -> tuple[str | None, str]:
    """(stack, reason); stack None with a reason when the folder is a project of no supported stack."""
    web, reason = _web_stack(files, package)
    backend = None
    if "go.mod" in files:
        backend = "go"
    elif files & {"pyproject.toml", "setup.py"} or (
            # requirements.txt alone (mkdocs, tooling) is a python app only next to python code
            "requirements.txt" in files and (any(f.endswith(".py") for f in files) or has_src)):
        backend = "python"
    elif any(f.endswith((".csproj", ".sln")) for f in files):
        backend = "dotnet"
    if backend and web:
        return backend, f"also a {web} app in the same folder; one stack per path, move it or add it by hand"
    if backend:
        return backend, ""
    if web == "typescript" and _package_of_tools(package, has_src, has_app_below):
        return None, TOOLS_REASON
    return web, reason


def _database(text: str) -> tuple[str | None, str]:
    found = [db for db, pat in DB_PATTERNS.items() if pat.search(text)]
    if len(found) > 1:
        return None, f"drivers for both {' and '.join(found)}; set 'database' by hand"
    return (found[0], "") if found else (None, "")
