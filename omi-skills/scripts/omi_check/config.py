"""Load and validate `<project>/.omi-skills.json`."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from .stacks import DB_PROJECT_ENGINES, DEFAULT_MIGRATIONS, STACKS

CONFIG_NAME = ".omi-skills.json"
STATE_DIR = ".omi-skills"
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


def _str_list(data: dict, key: str) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{CONFIG_NAME}: '{key}' must be a list of strings")
    return value


def _app(root: Path, i: int, raw) -> App:
    where = f"{CONFIG_NAME}: apps[{i}]"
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
        return App(path, stack, database, "*/tables")
    migrations = raw.get("migrations") or DEFAULT_MIGRATIONS.get(stack)
    return App(path, stack, database, migrations)


def load_config(root: Path) -> Config | None:
    """Return None when the project has no config; raise ConfigError when it is invalid."""
    root = Path(root)
    file = root / CONFIG_NAME
    if not file.is_file():
        return None
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"{CONFIG_NAME}: invalid JSON ({e.msg}, line {e.lineno})") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{CONFIG_NAME}: invalid JSON, top level must be an object")
    apps = data.get("apps")
    if not isinstance(apps, list) or not apps:
        raise ConfigError(f"{CONFIG_NAME}: 'apps' must be a non-empty list")
    mode = data.get("mode", "block")
    if mode not in MODES:
        raise ConfigError(f"{CONFIG_NAME}: mode '{mode}' is not one of {', '.join(MODES)}")
    return Config(
        root=root,
        apps=[_app(root, i, a) for i, a in enumerate(apps)],
        verify=_str_list(data, "verify"),
        ignore=_str_list(data, "ignore"),
        mode=mode,
    )
