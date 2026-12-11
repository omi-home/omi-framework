"""Squad settings and profiles (from omi-board), apps (from `.omi/omi-setting.json`), the workspace label, repos of
apps, and sibling plugins."""
import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[2]


class SquadError(Exception):
    """A user error. CLI exit 1."""


class ConfigError(Exception):
    """A bad root or config. CLI exit 2."""


class InfraError(Exception):
    """Docker, hub, harness or board unavailable. CLI exit 3."""


@dataclass(frozen=True)
class Squad:
    root: Path
    base_branch: str
    max_parallel: int
    max_attempts: int
    gate_slots: int
    profiles: dict
    apps: list
    label: str


def label_of(path: str) -> str:
    """Docker label value for a workspace: same folder, same label, whatever the drive letter's case."""
    return hashlib.sha1(str(path).replace("\\", "/").lower().encode("utf-8")).hexdigest()[:10]


def _err(message: str) -> ConfigError:
    return ConfigError(f".omi/omi-setting.json: {message}")


def load(root: Path) -> Squad:
    """`skills.apps` from omi-setting.json; settings and profiles from omi-board (it validates them on write)."""
    from .board import Board   # board.py imports this module
    root = Path(root).resolve()   # git -C <repo> reads a relative hub path against the repo
    path = root / ".omi" / "omi-setting.json"
    try:
        setting = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        raise _err(str(exc).splitlines()[0]) from exc
    if not isinstance(setting, dict):
        raise _err("must be a JSON object")
    if "squad" in setting:
        raise ConfigError(".omi/omi-setting.json still has a squad section: "
                          "run omi_board.py squad-config import-setting")
    apps = setting.get("skills", {}).get("apps", []) if isinstance(setting.get("skills"), dict) else []
    config = Board(root).call("squad-config", "show")
    settings = config["settings"]
    profiles = {p["name"]: {k: p[k] for k in ("harness", "role", "model", "effort", "account")}
                for p in config["profiles"]}
    return Squad(root=root, base_branch=settings["base_branch"], max_parallel=settings["max_parallel"],
                 max_attempts=settings["max_attempts"],
                 gate_slots=settings.get("gate_slots", 2), profiles=profiles, apps=list(apps), label=label_of(str(root)))


def repo_of(root: Path, app_path: str) -> str:
    """POSIX path, relative to root, of the git root that holds the app."""
    app = Path(root) / app_path
    result = subprocess.run(["git", "-C", str(app), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    top = Path(result.stdout.strip()) if result.returncode == 0 else None
    root_abs = Path(root).resolve()
    if top is None or top.resolve() == root_abs or root_abs not in top.resolve().parents:
        raise SquadError(f"{app_path}: not inside a git repository")
    return top.resolve().relative_to(root_abs).as_posix()


def _same(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(a)).lower() == os.path.normcase(os.path.normpath(str(b))).lower()


def _norm(path: str) -> str:
    path = path.strip().removeprefix("./").rstrip("/")
    return "" if path == "." else path


def verify_entries(app: dict) -> list[tuple[str, list[str]]]:
    """(command, paths) per `verify` entry: a string runs always (no paths); an object may name the paths it covers."""
    entries = []
    for i, entry in enumerate(app.get("verify", []), 1):
        if isinstance(entry, str):
            entries.append((entry, []))
        elif isinstance(entry, dict) and isinstance(entry.get("run"), str) and entry["run"]:
            entries.append((entry["run"], [_norm(p) for p in entry.get("paths", [])]))
        else:
            raise _err(f"{app.get('path', '?')}: 'verify' entry {i} needs a non-empty 'run'")
    return entries


def covers(app_path: str, repo: str, paths: list[str], files: list[str]) -> bool:
    """True when `paths` is empty or a task file (repo-relative) equals or lies under one of them (relative to the
    app folder); a folder entry (ending in `/`) also matches a target inside it."""
    if not paths:
        return True
    base = _norm(app_path.removeprefix(repo).lstrip("/")) if repo else _norm(app_path)
    for path in paths:
        target = "/".join(x for x in (base, _norm(path)) if x)
        if not target or any(f == target or f.startswith(target + "/") or
                             (f.endswith("/") and (target == f.rstrip("/") or target.startswith(f))) for f in files):
            return True
    return False


def locate_plugin(name: str, root: Path, env_var: str, home: Path = Path.home()) -> Path:
    """Plugin root folder: env override, else the sibling folder of this checkout's omi-squad (an installed
    omi-squad has none in the plugin cache), else this workspace's install."""
    override = os.environ.get(env_var)
    if override:
        return Path(override)
    sibling = PLUGIN_DIR.parent / name
    if sibling.is_dir():
        return sibling
    installed = Path(home) / ".claude" / "plugins" / "installed_plugins.json"
    try:
        entries = json.loads(installed.read_text(encoding="utf-8")).get("plugins", {}).get(f"{name}@omi-framework", [])
    except (OSError, ValueError, AttributeError):
        entries = []
    for entry in entries:
        if isinstance(entry, dict) and entry.get("projectPath") and _same(entry["projectPath"], Path(root).resolve()):
            return Path(entry["installPath"])
    raise ConfigError(f"{name} not found: install it in this workspace "
                      f"(claude plugin install {name}@omi-framework --scope project) or set {env_var}")
