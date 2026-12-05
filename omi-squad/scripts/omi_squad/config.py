"""The `squad` section of `.omi/omi-setting.json`, the workspace label, repos of apps, and sibling plugins."""
import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[2]
ADAPTERS = ("claudecode",)
ROLES = ("engineer", "reviewer")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULTS = {
    "runner": "docker",
    "baseBranch": "develop",
    "maxParallel": 2,
    "maxAttempts": 2,
    "harnesses": {"claudecode": {"auth": "subscription"}},
    "profiles": {
        "engineer": {"harness": "claudecode", "role": "engineer", "model": "sonnet", "effort": "medium"},
        "engineer-deep": {"harness": "claudecode", "role": "engineer", "model": "opus", "effort": "high"},
        "reviewer": {"harness": "claudecode", "role": "reviewer", "model": "opus", "effort": "high"},
    },
}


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
    profiles: dict
    apps: list
    label: str


def label_of(path: str) -> str:
    """Docker label value for a workspace: same folder, same label, whatever the drive letter's case."""
    return hashlib.sha1(str(path).replace("\\", "/").lower().encode("utf-8")).hexdigest()[:10]


def _err(message: str) -> ConfigError:
    return ConfigError(f".omi/omi-setting.json: {message}")


def _positive(squad: dict, key: str) -> int:
    value = squad[key]
    if type(value) is not int or value < 1:
        raise _err(f"squad.{key} '{value}' must be a whole number of 1 or more")
    return value


def _profiles(squad: dict) -> dict:
    profiles = squad["profiles"]
    if not isinstance(profiles, dict):
        raise _err("squad.profiles must be an object of name -> {harness, role, model, effort}")
    for name, p in profiles.items():
        where = f"squad.profiles.{name}"
        if not isinstance(p, dict):
            raise _err(f"{where} must be an object with harness, role, model, effort")
        if p.get("harness") not in squad["harnesses"] or p.get("harness") not in ADAPTERS:
            raise _err(f"{where}.harness '{p.get('harness')}' has no adapter; use one of {', '.join(ADAPTERS)}")
        if p.get("role") not in ROLES:
            raise _err(f"{where}.role '{p.get('role')}' has no template; use {' or '.join(ROLES)}")
        if p.get("effort") not in EFFORTS:
            raise _err(f"{where}.effort '{p.get('effort')}' must be one of {', '.join(EFFORTS)}")
        if not isinstance(p.get("model"), str) or not p["model"]:
            raise _err(f"{where}.model must be a model name such as sonnet or opus")
    return profiles


def load(root: Path) -> Squad:
    root = Path(root).resolve()   # git -C <repo> reads a relative hub path against the repo
    path = root / ".omi" / "omi-setting.json"
    try:
        setting = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        raise _err(str(exc).splitlines()[0]) from exc
    if not isinstance(setting, dict):
        raise _err("must be a JSON object")
    raw = setting.get("squad", {})
    if not isinstance(raw, dict):
        raise _err("squad must be an object")
    unknown = sorted(set(raw) - set(DEFAULTS))
    if unknown:
        raise _err(f"unknown key squad.{unknown[0]}; known keys: {', '.join(DEFAULTS)}")
    squad = {**DEFAULTS, **raw}
    if squad["runner"] != "docker":
        raise _err(f"squad.runner '{squad['runner']}' is not supported; v1 runs only 'docker'")
    if not isinstance(squad["harnesses"], dict):
        raise _err("squad.harnesses must be an object")
    apps = setting.get("skills", {}).get("apps", []) if isinstance(setting.get("skills"), dict) else []
    return Squad(root=root, base_branch=str(squad["baseBranch"]), max_parallel=_positive(squad, "maxParallel"),
                 max_attempts=_positive(squad, "maxAttempts"), profiles=_profiles(squad), apps=list(apps),
                 label=label_of(str(root)))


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


def locate_plugin(name: str, root: Path, env_var: str, home: Path = Path.home()) -> Path:
    """Plugin root folder: env override, else this workspace's install, else the dev sibling folder."""
    override = os.environ.get(env_var)
    if override:
        return Path(override)
    installed = Path(home) / ".claude" / "plugins" / "installed_plugins.json"
    try:
        entries = json.loads(installed.read_text(encoding="utf-8")).get("plugins", {}).get(f"{name}@omi-framework", [])
    except (OSError, ValueError, AttributeError):
        entries = []
    for entry in entries:
        if isinstance(entry, dict) and entry.get("projectPath") and _same(entry["projectPath"], Path(root).resolve()):
            return Path(entry["installPath"])
    sibling = PLUGIN_DIR.parent / name
    if sibling.is_dir():
        return sibling
    raise ConfigError(f"{name} not found: install it in this workspace "
                      f"(claude plugin install {name}@omi-framework --scope project) or set {env_var}")
