"""Load and validate omi-skills' config: section `skills` of `<workspace>/.omi/omi-setting.json`,
else the legacy `<workspace>/.omi-skills.json` (read until 0.6.0)."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from .stacks import DB_PROJECT_ENGINES, DEFAULT_MIGRATIONS, STACKS

SETTINGS_PATH = ".omi/omi-setting.json"
STATE_DIR = ".omi/state"
LEGACY_CONFIG = ".omi-skills.json"
LEGACY_STATE_DIR = ".omi-skills"
SETTINGS_VERSION = 1
DATABASES = ("postgres", "mssql")
MODES = ("block", "warn")


class ConfigError(Exception):
    pass


@dataclass
class App:
    path: str
    stack: str
    database: str | None = None
    migrations: str | None = None
    verify: list[str] = field(default_factory=list)

    def docs_dir(self) -> str:
        """App-relative folder of the schema docs."""
        return "docs" if self.stack == "database" else "docs/database"

    def project_path(self, rel: str) -> str:
        """App-relative path → project-relative path (an app may be the project root, path '.')."""
        return rel if self.path == "." else f"{self.path}/{rel}"


@dataclass
class Config:
    root: Path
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


def _verify_list(data: dict, key: str, where: str) -> list[str]:
    """The command strings of `key`. An entry is a command (runs at every gate) or
    {"run": cmd, "paths": [...]}: omi-squad reads the paths, omi-check only checks them here."""
    value = data.get(key, [])
    if not isinstance(value, list):
        raise ConfigError(f"{where}: '{key}' must be a list of strings")
    commands = []
    for n, entry in enumerate(value, 1):
        at = f"{where}: '{key}' entry {n}"
        if isinstance(entry, str):
            commands.append(entry)
            continue
        if not isinstance(entry, dict):
            raise ConfigError(f"{at} must be a string or an object")
        run = entry.get("run")
        if not isinstance(run, str) or not run.strip():
            raise ConfigError(f"{at} needs a non-empty 'run'")
        if "paths" in entry:
            paths = entry["paths"]
            if not isinstance(paths, list) or not all(isinstance(p, str) and p.strip() for p in paths):
                raise ConfigError(f"{at}: 'paths' must be a list of non-empty strings")
            for p in paths:
                norm = p.removeprefix("./")
                if norm.startswith("/") or ".." in norm.rstrip("/").split("/"):
                    raise ConfigError(f"{at}: path '{p}' must be relative without '..'")
        commands.append(run)
    return commands


def _app(root: Path, i: int, raw, prefix: str) -> App:
    where = f"{prefix}apps[{i}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be an object")
    raw_path = str(raw.get("path") or "").strip().replace("\\", "/")
    if not raw_path:
        raise ConfigError(f"{where}: 'path' is required (use \".\" for the project root)")
    path = raw_path.removeprefix("./").strip("/") or "."
    if not (root / path).is_dir():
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
    return App(path, stack, database, migrations, _verify_list(raw, "verify", where))


def _read_json(file: Path, name: str):
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"{name}: invalid JSON ({e.msg}, line {e.lineno})") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{name}: invalid JSON, top level must be an object")
    return data


def read_settings(root: Path) -> dict | None:
    """The parsed `.omi/omi-setting.json` (every module's sections), or None when absent."""
    file = Path(root) / SETTINGS_PATH
    if not file.is_file():
        return None
    data = _read_json(file, SETTINGS_PATH)
    version = data.get("version", SETTINGS_VERSION)
    if version != SETTINGS_VERSION:
        raise ConfigError(f"{SETTINGS_PATH}: version {version} is not supported (expected {SETTINGS_VERSION})")
    return data


def _source(root: Path) -> tuple[str, dict] | None:
    """(file read, skills data): the settings file's `skills` section wins over the legacy file."""
    settings = read_settings(root)
    if settings is not None and "skills" in settings:
        return SETTINGS_PATH, settings["skills"]
    legacy = root / LEGACY_CONFIG
    if legacy.is_file():
        return LEGACY_CONFIG, _read_json(legacy, LEGACY_CONFIG)
    return None


def state_dir(root: Path) -> Path:
    """Folder for baseline/state/stop-guard: legacy folder only while the legacy config is the one read."""
    root = Path(root)
    if "skills" not in (read_settings(root) or {}) and (root / LEGACY_CONFIG).is_file():
        return root / LEGACY_STATE_DIR
    return root / STATE_DIR


def load_config(root: Path) -> Config | None:
    """Return None when the project is not opted in; raise ConfigError when the config is invalid."""
    root = Path(root)
    found = _source(root)
    if found is None:
        return None
    source, data = found
    # Messages: `.omi/omi-setting.json: skills.apps[0]: ...` or legacy `.omi-skills.json: apps[0]: ...`.
    prefix = f"{source}: skills." if source == SETTINGS_PATH else f"{source}: "
    top = prefix.removesuffix(".").removesuffix(": ")
    if not isinstance(data, dict):
        raise ConfigError(f"{top}: must be an object")
    apps = data.get("apps")
    if not isinstance(apps, list) or not apps:
        raise ConfigError(f"{top}: 'apps' must be a non-empty list")
    mode = data.get("mode", "block")
    if mode not in MODES:
        raise ConfigError(f"{top}: mode '{mode}' is not one of {', '.join(MODES)}")
    architecture = data.get("architecture", False)
    if not isinstance(architecture, bool):
        raise ConfigError(f"{top}: 'architecture' must be a boolean (skills.architecture)")
    return Config(
        root=root,
        apps=[_app(root, i, a, prefix) for i, a in enumerate(apps)],
        verify=_verify_list(data, "verify", top),
        ignore=_str_list(data, "ignore", top),
        mode=mode,
        architecture=architecture,
        source=source,
    )
