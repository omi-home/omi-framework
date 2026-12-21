"""Setup helpers, so the setup skill runs scripts instead of reading files itself.

python omi_setup.py detect    [--root DIR] [--json] [--write]
python omi_setup.py migrate   [--root DIR]
python omi_setup.py isolation [--root DIR] [--json] [--apply ID ...]
python omi_setup.py scaffold  [--root DIR] --app PATH --stack S [--name N] [--database D]

detect:    finds apps, stacks, databases, migrations folders and verify commands; prints
           the proposed `skills` section (--write adds it to .omi/omi-setting.json if it has none).
migrate:   moves a legacy .omi-skills.json and .omi-skills/ state into .omi/omi-setting.json
           (section `skills`) and .omi/state/.
isolation: lists skills from other sources visible in the project, flags the ones that do
           an omi job, and with --apply turns them off in <root>/.claude/settings.json.
scaffold:  copies templates/<stack>/ (database: templates/database/<engine>/) into the app,
           naming {{name}} in the stack's casing; never overwrites a file.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from omi_skills.shared.domain.config import (LEGACY_CONFIG, LEGACY_STATE_DIR, SETTINGS_PATH, SETTINGS_VERSION,  # noqa: E402
                                              STATE_DIR, ConfigError)
from omi_skills.shared.adapters.settings_file import read_settings  # noqa: E402
from omi_skills.shared.domain.stacks import DB_PROJECT_ENGINES, DEFAULT_MIGRATIONS, NO_SCAFFOLD, STACKS, to_kebab, to_pascal, to_snake  # noqa: E402
from omi_skills.shared.adapters.file_walk import IGNORED_DIRS  # noqa: E402

SKIP_DIRS = IGNORED_DIRS | {".claude", ".idea", ".vscode"}
MAX_DEPTH = 4
BACKENDS = ("go", "python", "dotnet")
DB_PATTERNS = {
    "postgres": re.compile(r"(?i)jackc/pgx|lib/pq|psycopg|asyncpg|npgsql"),
    "mssql": re.compile(r"(?i)go-mssqldb|pyodbc|pymssql|\bmssql\b|Microsoft\.Data\.SqlClient|EntityFrameworkCore\.SqlServer"),
}
# Run inside the app folder; SessionStart prefixes `cd <app> && `.
TEST_COMMANDS = {"go": "go test ./...", "python": "python3 -m pytest -n 10 --dist worksteal -q -p no:cacheprovider",
                 "dotnet": "dotnet test"}
STATE_FILES = ("state.json", "stop-guard", "baseline.json")


# ---------------------------------------------------------------- detect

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


def _deps(pkg: dict) -> dict:
    out = {}
    for key in ("dependencies", "devDependencies"):
        if isinstance(pkg.get(key), dict):
            out.update(pkg[key])
    return out


def _package(here: Path) -> dict | None:
    try:
        pkg = json.loads(_read(here / "package.json") or "{}")
    except json.JSONDecodeError:
        return None
    return pkg if isinstance(pkg, dict) else None


def _web_stack(here: Path, files: set[str]) -> tuple[str | None, str]:
    if "package.json" not in files:
        return None, ""
    pkg = _package(here)
    if pkg is None:
        return None, "package.json is not a valid JSON object"
    deps = _deps(pkg)
    if "next" in deps:
        return "nextjs", ""
    if "react" in deps:
        return "react", ""
    return None, "package.json without react or next"


def _stack_of(here: Path, files: set[str]) -> tuple[str | None, str]:
    """(stack, reason); stack None with a reason when the folder is a project of no supported stack."""
    web, reason = _web_stack(here, files)
    backend = None
    if "go.mod" in files:
        backend = "go"
    elif files & {"pyproject.toml", "setup.py"} or (
            # requirements.txt alone (mkdocs, tooling) is a python app only next to python code
            "requirements.txt" in files and (any(f.endswith(".py") for f in files) or (here / "src").is_dir())):
        backend = "python"
    elif any(f.endswith((".csproj", ".sln")) for f in files):
        backend = "dotnet"
    if backend and web:
        return backend, f"also a {web} app in the same folder; one stack per path, move it or add it by hand"
    if backend:
        return backend, ""
    return web, reason


def _dependency_text(here: Path, files: set[str]) -> str:
    names = [f for f in files if f in ("go.mod", "pyproject.toml", "requirements.txt", "setup.py", "Pipfile")
             or f.endswith(".csproj")]
    text = "".join(_read(here / f) for f in names)
    if any(f.endswith(".sln") for f in files):  # projects of a solution sit in subfolders
        text += "".join(_read(Path(here, rel, f)) for rel, _, names in _walk(here) for f in names
                        if f.endswith(".csproj"))
    return text


def _database(text: str) -> tuple[str | None, str]:
    found = [db for db, pat in DB_PATTERNS.items() if pat.search(text)]
    if len(found) > 1:
        return None, f"drivers for both {' and '.join(found)}; set 'database' by hand"
    return (found[0], "") if found else (None, "")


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


def detect(root: Path) -> dict:
    """Return {"config": proposed `skills` section, "notes": [...]}."""
    apps, notes = [], []
    for rel, here, files in _walk_dirs(root):
        # Nothing inside a database project is another app (it may hold tooling of its own).
        if any(a["stack"] == "database" and rel.startswith(a["path"] + "/") for a in apps):
            continue
        db_project = _database_project(rel, here)
        if db_project:
            apps.append({"path": rel, "stack": "database", "database": db_project, "_tests": False})
            continue
        stack, reason = _stack_of(here, files)
        if stack is None:
            if reason:
                notes.append(f"{rel}: left out ({reason})")
            continue
        if reason:
            notes.append(f"{rel}: {reason}")
        # A nested folder of the same stack (a csproj under its solution, a sub-package) is part of that app.
        if any(a["stack"] == stack and (a["path"] == "." or rel.startswith(a["path"] + "/")) for a in apps):
            continue
        app = {"path": rel, "stack": stack}
        if stack in BACKENDS:
            db, why = _database(_dependency_text(here, files))
            if why:
                notes.append(f"{rel}: {why}")
            if db:
                app["database"] = db
                mig, why = _migrations(here, stack)
                if mig:
                    app["migrations"] = mig
                if why:
                    notes.append(f"{rel}: {why}")
        app["_tests"] = (_has_tests(here, stack) if stack in TEST_COMMANDS
                         else "test" in ((_package(here) or {}).get("scripts") or {}))
        apps.append(app)

    verify = ["make test"] if _makefile_test(root) else []
    for a in apps:
        has_tests = a.pop("_tests")
        if verify or a["stack"] == "database":
            continue
        if has_tests:
            a["verify"] = [TEST_COMMANDS.get(a["stack"], "npm test")]
            if a["stack"] == "python":
                notes.append(f"{a['path']}: verify uses pytest-xdist: install pytest and pytest-xdist>=3.2")
        else:
            notes.append(f"{a['path']}: no tests found, no verify command")
    if not apps:
        notes.append("no app of a supported stack found (go, python, dotnet, react, nextjs, database project)")
    return {"config": {"apps": apps, "verify": verify, "mode": "block"}, "notes": notes}


# ---------------------------------------------------------------- settings file


def repo_root_error(root: Path) -> str | None:
    if (root / ".git").exists():
        return (f"omi-setup: {root.as_posix()} is a git repository root; install omi-framework in the "
                f"workspace folder that holds it (for example {root.parent.as_posix()})")
    return None


def _with_skills(root: Path, skills: dict) -> dict:
    """The settings file with `skills` added, every other module's section kept."""
    try:
        settings = read_settings(root) or {}
    except ConfigError as e:
        raise ValueError(str(e)) from None
    if "skills" in settings:
        raise ValueError(f"{SETTINGS_PATH} already has a skills section, not overwritten")
    return {"version": SETTINGS_VERSION, **settings, "skills": skills}


def _save_settings(root: Path, data: dict) -> Path:
    target = root / SETTINGS_PATH
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="")
    return target


def write_skills(root: Path, skills: dict) -> Path:
    if (root / LEGACY_CONFIG).exists():
        raise ValueError(f"{LEGACY_CONFIG} exists; run migrate first")
    return _save_settings(root, _with_skills(root, skills))


def migrate(root: Path) -> list[str]:
    """Legacy config and state → .omi/. Every check runs before the first file is touched."""
    legacy = root / LEGACY_CONFIG
    if not legacy.is_file():
        raise ValueError("nothing to migrate")
    try:
        skills = json.loads(legacy.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{LEGACY_CONFIG}: invalid JSON ({e.msg}, line {e.lineno})") from None
    _save_settings(root, _with_skills(root, skills))
    done = [f"moved {LEGACY_CONFIG} -> {SETTINGS_PATH} (skills)"]
    old = root / LEGACY_STATE_DIR
    for name in STATE_FILES:
        if (old / name).is_file():
            (root / STATE_DIR).mkdir(parents=True, exist_ok=True)
            os.replace(old / name, root / STATE_DIR / name)
            done.append(f"moved {LEGACY_STATE_DIR}/{name} -> {STATE_DIR}/{name}")
    legacy.unlink()
    (old / ".gitignore").unlink(missing_ok=True)
    try:
        old.rmdir()
        done.append(f"removed {LEGACY_STATE_DIR}/")
    except OSError:
        if old.is_dir():
            done.append(f"kept {LEGACY_STATE_DIR}/ (holds files omi-skills does not know)")
    return done


# ---------------------------------------------------------------- isolation

# omi job → words that show another skill does the same job (matched on name + description).
JOBS = {
    "brainstorm": r"brainstorm|design doc|clarify (?:intent|requirements)",
    "plan": r"implementation plans?|writing plans?|plan before (?:coding|code)",
    "execute": r"executing plans?|test[- ]driven|\btdd\b|red[- ]green",
    "debug": r"debug|root cause",
    "lean": r"yagni|minimal (?:code|change)|over-?engineer|simplif",
    "review": r"code review|review (?:a |the )?(?:change|diff|pr|pull request)",
    "review-feedback": r"review feedback|receiving (?:code )?review",
    "audit": r"\baudit\b|tech(?:nical)? debt",
    "ui-design": r"\bui\b|\bux\b|frontend design|design system",
    "e2e": r"playwright|browser (?:test|automation)|end[- ]to[- ]end",
    "commit": r"commit message",
    "brief": r"terse|concise (?:replies|answers|mode)|fewer tokens|token[- ]sav",
    "database": r"database schema|schema design|\bmigrations?\b|entity.relationship|\bpgschema\b",
    "backend": r"\bbackend\b|api endpoints?|rest api|golang|fastapi|django|flask|asp\.net",
}
JOB_PATTERNS = {job: re.compile(p, re.I) for job, p in JOBS.items()}
OMI_PLUGIN = re.compile(r"^omi-skills@")


def _frontmatter(text: str) -> dict:
    m = re.match(r"---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return {}
    meta, key = {}, None
    for line in m.group(1).splitlines():
        kv = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if kv:
            key, value = kv.group(1), kv.group(2).strip()
            meta[key] = "" if value in (">", "|", ">-", "|-") else value.strip("\"'")
        elif key and line.strip():
            meta[key] = (meta[key] + " " + line.strip()).strip()
    return meta


NOT_FOR = re.compile(r"\bnot for\b", re.I)


def _skills_in(folder: Path) -> list[dict]:
    out = []
    for md in sorted(folder.glob("*/SKILL.md")):
        meta = _frontmatter(_read(md))
        name = meta.get("name") or md.parent.name
        # "Not for: planning, debugging" names jobs the skill does NOT do.
        text = f"{name} {NOT_FOR.split(meta.get('description', ''))[0]}"
        out.append({"name": name, "jobs": [j for j, p in JOB_PATTERNS.items() if p.search(text)]})
    return out


def _load_json(path: Path) -> dict:
    try:
        data = json.loads(_read(path) or "{}")
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _synced_dirs(claude: Path) -> dict[str, Path]:
    """name → folder of plugins synced from the claude.ai account (best effort: an internal layout)."""
    out = {}
    for manifest in (claude / "plugins" / "synced").glob("*/*/.claude-plugin/plugin.json"):
        name = _load_json(manifest).get("name")
        if isinstance(name, str):
            out[name] = manifest.parent.parent
    return out


def _same_path(a, b: Path) -> bool:
    if not isinstance(a, str) or not a:
        return False
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(str(b)))


def isolation(root: Path, home: Path) -> dict:
    """Return {"plugins": [...], "skills": [...], "synced": bool, "notes": [...]}."""
    claude = home / ".claude"
    enabled: dict[str, bool] = {}
    for f in (claude / "settings.json", root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"):
        enabled.update(_dict(_load_json(f).get("enabledPlugins")))
    installed = _dict(_load_json(claude / "plugins" / "installed_plugins.json").get("plugins"))

    def entry(pid: str, source: str, folder: Path | None) -> dict:
        skills = _skills_in(folder / "skills") if folder else []
        return {"id": pid, "source": source, "skills": [s["name"] for s in skills],
                "jobs": sorted({j for s in skills for j in s["jobs"]})}

    plugins, notes = [], []
    for pid, entries in sorted(installed.items()):
        if OMI_PLUGIN.match(pid) or enabled.get(pid) is not True:
            continue
        here = [e for e in _list(entries) if isinstance(e, dict) and isinstance(e.get("installPath"), str)
                and (e.get("scope") == "user" or _same_path(e.get("projectPath"), root))]
        if here:
            plugins.append(entry(pid, "plugin", Path(here[-1]["installPath"])))
    synced_dirs = _synced_dirs(claude)
    for pid, on in sorted(enabled.items()):
        if pid.endswith("@synced") and on is True:
            folder = synced_dirs.get(pid.removesuffix("@synced"))
            plugins.append(entry(pid, "synced", folder))
            if folder is None:
                notes.append(f"{pid}: synced from claude.ai, not found on disk; check the session skill list")

    deny = set(_list(_dict(_load_json(root / ".claude" / "settings.json").get("permissions")).get("deny")))
    skills = []
    for source, folder in (("personal", claude / "skills"), ("project", root / ".claude" / "skills")):
        for s in _skills_in(folder):
            if f"Skill({s['name']})" not in deny:
                skills.append({"name": s["name"], "source": source, "jobs": s["jobs"]})
    synced = bool(_load_json(claude / "settings.json").get("syncClaudeAiSkills", True))
    if synced:
        notes.append("syncClaudeAiSkills is on: skills from the claude.ai account may also be listed in sessions")
    return {"plugins": plugins, "skills": skills, "synced": synced, "notes": notes}


def _strict_settings(path: Path) -> dict:
    """Settings to rewrite: refuse anything we could not round-trip without losing text."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError, OSError) as e:
        raise SystemExit(f"omi-setup: {path} is not valid UTF-8 JSON ({e}); fix it first") from None
    if not isinstance(data, dict):
        raise SystemExit(f"omi-setup: {path} is not a JSON object; fix it first")
    for key, kind in (("enabledPlugins", dict), ("permissions", dict)):
        if key in data and not isinstance(data[key], kind):
            raise SystemExit(f"omi-setup: {path}: '{key}' is not an object; fix it first")
    if "deny" in data.get("permissions", {}) and not isinstance(data["permissions"]["deny"], list):
        raise SystemExit(f"omi-setup: {path}: 'permissions.deny' is not a list; fix it first")
    return data


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # a crash mid-write never leaves a truncated settings file


def apply_isolation(root: Path, ids: list[str]) -> list[str]:
    """Turn off plugins (ids with '@') and deny standalone skills; keep every other key.
    settings.local.json overrides settings.json, so a plugin it enables is turned off there too."""
    path, local = root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"
    data, local_data = _strict_settings(path), _strict_settings(local)
    done, local_changed = [], False
    for i in ids:
        if "@" in i:
            data.setdefault("enabledPlugins", {})[i] = False
            done.append(f'enabledPlugins["{i}"] = false')
            if local_data.get("enabledPlugins", {}).get(i) is True:
                local_data["enabledPlugins"][i] = False
                local_changed = True
                done.append(f'enabledPlugins["{i}"] = false (settings.local.json)')
        else:
            deny = data.setdefault("permissions", {}).setdefault("deny", [])
            rule = f"Skill({i})"
            if rule not in deny:
                deny.append(rule)
            done.append(f"permissions.deny += {rule}")
    _write_json(path, data)
    if local_changed:
        _write_json(local, local_data)
    return done


# ---------------------------------------------------------------- output

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
NAME_CASE = {"go": to_kebab, "python": to_snake, "dotnet": to_pascal, "react": to_kebab, "nextjs": to_kebab,
             "postgres": to_snake}


def _template_dir(stack: str, database: str | None) -> Path:
    if stack not in STACKS:
        raise ValueError(f"stack '{stack}' is not one of {', '.join(STACKS)}")
    if stack != "database":
        return TEMPLATES / stack
    if database not in DB_PROJECT_ENGINES:
        raise ValueError("stack 'database' needs --database postgres")
    return TEMPLATES / stack / database


def scaffold(root: Path, app_path: str, stack: str, name: str | None = None,
             database: str | None = None) -> list[str]:
    """Copy the stack's skeleton into the app; return the project-relative paths created."""
    source = _template_dir(stack, database)
    app_path = app_path.replace("\\", "/").removeprefix("./").strip("/") or "."
    app_dir = Path(root) / app_path
    target = app_dir / "src" if stack == "nextjs" and (app_dir / "src" / "app").is_dir() else app_dir
    rendered = NAME_CASE[database if stack == "database" else stack](name or app_dir.resolve().name)
    created = []
    for src in sorted(p for p in source.rglob("*") if p.is_file()):
        dest = target / src.relative_to(source).as_posix().replace("{{name}}", rendered)
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src.read_text(encoding="utf-8").replace("{{name}}", rendered), encoding="utf-8", newline="\n")
        created.append(dest.relative_to(root).as_posix())
    return created


def _print_detect(result: dict) -> None:
    print(json.dumps(result["config"], indent=2, ensure_ascii=False))
    for n in result["notes"]:
        print(f"note: {n}")


def _print_isolation(result: dict) -> None:
    flagged = 0
    for p in result["plugins"]:
        mark = f"overlaps {', '.join(p['jobs'])}" if p["jobs"] else "no overlap found"
        flagged += bool(p["jobs"])
        print(f"plugin {p['id']} ({p['source']}): {mark}")
        if p["skills"]:
            print(f"  skills: {', '.join(p['skills'])}")
    for s in result["skills"]:
        mark = f"overlaps {', '.join(s['jobs'])}" if s["jobs"] else "no overlap found"
        flagged += bool(s["jobs"])
        print(f"skill {s['name']} ({s['source']}): {mark}")
    for n in result["notes"]:
        print(f"note: {n}")
    if not result["plugins"] and not result["skills"]:
        print("omi-setup: no skills from other sources found on disk")
    else:
        print(f"omi-setup: {flagged} overlapping; turn off with: isolation --apply <plugin@marketplace|skill> ...")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omi-setup")
    p.add_argument("command", choices=("detect", "migrate", "isolation", "scaffold"))
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--json", action="store_true")
    p.add_argument("--write", action="store_true", help=f"detect: add the skills section to {SETTINGS_PATH} if it has none")
    p.add_argument("--apply", nargs="+", metavar="ID", help="isolation: plugin ids or skill names to turn off")
    p.add_argument("--app", help="scaffold: app path, relative to the root")
    p.add_argument("--stack", help="scaffold: " + " | ".join(s for s in STACKS if s not in NO_SCAFFOLD))
    p.add_argument("--name", help="scaffold: name for {{name}} (default: the app folder's name)")
    p.add_argument("--database", help="scaffold: postgres, for stack database")
    p.add_argument("--home", default=str(Path.home()), help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    root = Path(args.root).resolve()  # project-scoped plugins are matched by absolute path

    if args.command == "scaffold":
        if not args.app or not args.stack:
            p.error("scaffold needs --app and --stack")
        if args.stack in NO_SCAFFOLD:
            print(f"omi-setup: stack {args.stack} has no scaffold", file=sys.stderr)
            return 1
        try:
            created = scaffold(root, args.app, args.stack, args.name, args.database)
        except ValueError as e:
            print(f"omi-setup: {e}", file=sys.stderr)
            return 2
        for path in created:
            print(f"created {path}")
        total = sum(1 for f in _template_dir(args.stack, args.database).rglob("*") if f.is_file())
        print(f"omi-setup: {len(created)} created, {total - len(created)} already there")
        return 0

    if args.command == "migrate" or (args.command == "detect" and args.write):
        error = repo_root_error(root)
        if error:
            print(error, file=sys.stderr)
            return 2

    if args.command == "migrate":
        try:
            lines = migrate(root)
        except ValueError as e:
            print(f"omi-setup: {e}", file=sys.stderr)
            return 1
        for line in lines:
            print(line)
        return 0

    if args.command == "detect":
        result = detect(root)
        if args.write:
            if not result["config"]["apps"]:
                print("omi-setup: no apps found, nothing written", file=sys.stderr)
                return 1
            try:
                write_skills(root, result["config"])
            except ValueError as e:
                print(f"omi-setup: {e}", file=sys.stderr)
                return 1
        print(json.dumps(result, ensure_ascii=False)) if args.json else _print_detect(result)
        if args.write:
            print(f"omi-setup: wrote {SETTINGS_PATH} (skills)", file=sys.stderr if args.json else sys.stdout)
        return 0

    if args.apply:
        for line in apply_isolation(root, args.apply):
            print(line)
        print("omi-setup: settings updated")
        return 0
    result = isolation(root, Path(args.home))
    print(json.dumps(result, ensure_ascii=False)) if args.json else _print_isolation(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
