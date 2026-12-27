"""Load and validate omi-skills' config data without reading the filesystem."""
from dataclasses import dataclass, field
from pathlib import PurePath, PureWindowsPath
from typing import Callable

from .layer_table import ConfigError, LayerTable, parse as parse_layers
from .stacks import DB_PROJECT_ENGINES, DEFAULT_MIGRATIONS, STACKS

SETTINGS_PATH = ".omi/omi-setting.json"
STATE_DIR = ".omi/state"
LEGACY_CONFIG = ".omi-skills.json"
LEGACY_STATE_DIR = ".omi-skills"
SETTINGS_VERSION = 1
DATABASES = ("postgres", "mssql")
MODES = ("block", "warn")


@dataclass(frozen=True)
class Command:
    run: str
    paths: tuple[str, ...]


@dataclass
class App:
    path: str
    stack: str
    database: str | None = None
    migrations: str | None = None
    verify: list[str] = field(default_factory=list)
    layers: LayerTable | None = None
    lint: list[Command] = field(default_factory=list)

    def docs_dir(self) -> str:
        """App-relative folder of the schema docs."""
        return "docs" if self.stack == "database" else "docs/database"

    def project_path(self, rel: str) -> str:
        """App-relative path → project-relative path (an app may be the project root, path '.')."""
        return rel if self.path == "." else f"{self.path}/{rel}"


@dataclass
class Config:
    root: PurePath
    apps: list[App] = field(default_factory=list)
    verify: list[str] = field(default_factory=list)
    ignore: list[str] = field(default_factory=list)
    mode: str = "block"
    architecture: bool = False
    source: str = SETTINGS_PATH


def _str_list(data: dict, key: str, where: str) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where}: '{key}' must be a list of strings")
    return value


def _commands(data: dict, key: str, where: str, belongs: str = "") -> list[Command]:
    """The commands of `key` (`verify` or `lint`). An entry is a command (runs at every gate) or
    {"run": cmd, "paths": [...]}; an app's `verify` object may also name the `coverage` file it writes.
    A list that may not hold `coverage` says in `belongs` where it goes."""
    value = data.get(key, [])
    if not isinstance(value, list):
        raise ConfigError(f"{where}: '{key}' must be a list of strings")
    commands = []
    for n, entry in enumerate(value, 1):
        at = f"{where}: '{key}' entry {n}"
        if isinstance(entry, str):
            commands.append(Command(entry, ()))
            continue
        if not isinstance(entry, dict):
            raise ConfigError(f"{at} must be a string or an object")
        run = entry.get("run")
        if not isinstance(run, str) or not run.strip():
            raise ConfigError(f"{at} needs a non-empty 'run'")
        paths = []
        if "paths" in entry:
            paths = entry["paths"]
            if not isinstance(paths, list) or not all(isinstance(p, str) and p.strip() for p in paths):
                raise ConfigError(f"{at}: 'paths' must be a list of non-empty strings")
            for p in paths:
                norm = p.removeprefix("./")
                if norm.startswith("/") or ".." in norm.rstrip("/").split("/"):
                    raise ConfigError(f"{at}: path '{p}' must be relative without '..'")
        if "coverage" in entry:
            if belongs:
                raise ConfigError(f"{at}: 'coverage' belongs in {belongs}")
            report = entry["coverage"]
            # Windows rules read both separators, and an anchor is a root or a drive.
            if (not isinstance(report, str) or not report.strip() or PureWindowsPath(report).anchor
                    or ".." in PureWindowsPath(report).parts):
                raise ConfigError(f"{at}: 'coverage' must be a relative path without '..'")
        commands.append(Command(run, tuple(paths)))
    return commands


def _verify_list(data: dict, key: str, where: str, belongs: str = "") -> list[str]:
    return [c.run for c in _commands(data, key, where, belongs)]


def _app(root: PurePath, i: int, raw, prefix: str, is_dir: Callable[[str], bool]) -> App:
    where = f"{prefix}apps[{i}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be an object")
    raw_path = str(raw.get("path") or "").strip().replace("\\", "/")
    if not raw_path:
        raise ConfigError(f'{where}: \'path\' is required (use "." for the project root)')
    path = raw_path.removeprefix("./").strip("/") or "."
    if not is_dir(path):
        raise ConfigError(f"{where}: path '{path}' is not a folder in {root}")
    stack = raw.get("stack")
    if stack not in STACKS:
        raise ConfigError(f"{where}: stack '{stack}' is not one of {', '.join(STACKS)}")
    database = raw.get("database")
    if database is not None and database not in DATABASES:
        raise ConfigError(f"{where}: database '{database}' is not one of {', '.join(DATABASES)}")
    if stack == "database":
        if database not in DB_PROJECT_ENGINES:
            raise ConfigError(f"{where}: stack 'database' needs 'database': 'postgres' "
                              "(SQL Server database projects are not supported yet)")
        migrations = "*/tables"
    else:
        migrations = raw.get("migrations") or DEFAULT_MIGRATIONS.get(stack)
    table = parse_layers({**raw, "stack": stack}, where)
    return App(path, stack, database, migrations, _verify_list(raw, "verify", where), table,
               _commands(raw, "lint", where, "'verify'"))


def parse_skills(root: PurePath, source: str, data: object,
                 is_dir: Callable[[str], bool]) -> Config:
    """Parse the skills section with filesystem checks supplied by the adapter."""
    prefix = f"{source}: skills." if source == SETTINGS_PATH else f"{source}: "
    top = prefix.removesuffix(".").removesuffix(": ")
    if not isinstance(data, dict):
        raise ConfigError(f"{top}: must be an object")
    apps = data.get("apps")
    if not isinstance(apps, list):
        raise ConfigError(f"{top}: 'apps' must be a list")
    mode = data.get("mode", "block")
    if mode not in MODES:
        raise ConfigError(f"{top}: mode '{mode}' is not one of {', '.join(MODES)}")
    architecture = data.get("architecture", False)
    if not isinstance(architecture, bool):
        raise ConfigError(f"{top}: 'architecture' must be a boolean (skills.architecture)")
    return Config(
        root=root,
        apps=[_app(root, i, a, prefix, is_dir) for i, a in enumerate(apps)],
        verify=_verify_list(data, "verify", top, "an app's 'verify'"),
        ignore=_str_list(data, "ignore", top),
        mode=mode,
        architecture=architecture,
        source=source,
    )
