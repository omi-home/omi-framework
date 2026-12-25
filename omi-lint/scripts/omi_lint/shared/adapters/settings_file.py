"""Read the workspace settings and choose the active state directory."""
import json
from pathlib import Path

from ..domain.config import (
    LEGACY_CONFIG,
    LEGACY_STATE_DIR,
    SETTINGS_PATH,
    SETTINGS_VERSION,
    STATE_DIR,
    Config,
    ConfigError,
    parse_skills,
)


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
    return parse_skills(root, source, data, is_dir=lambda p: (root / p).is_dir())
