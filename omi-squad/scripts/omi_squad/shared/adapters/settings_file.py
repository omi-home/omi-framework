"""Squad settings from the board and `.omi/omi-setting.json`, the repo holding an app, sibling plugins."""
import json
import os
import subprocess
from pathlib import Path

from ..domain.errors import ConfigError, SquadError
from ..domain.squad import Squad, label_of

PLUGIN_DIR = Path(__file__).resolve().parents[4]


def _err(message: str) -> ConfigError:
    return ConfigError(f".omi/omi-setting.json: {message}")


def _field_feedback(section) -> dict | None:
    """The `field_feedback` section with its defaults; None when it names no framework workspace."""
    if section is None:
        return None
    if not isinstance(section, dict):
        raise _err("field_feedback must be an object")
    workspace = section.get("workspace")
    if workspace is not None and not isinstance(workspace, str):
        raise _err("field_feedback.workspace must be a string")
    label = section.get("project_label", True)
    if not isinstance(label, bool):
        raise _err("field_feedback.project_label must be true or false")
    redact = section.get("redact", [])
    if not isinstance(redact, list) or not all(isinstance(word, str) for word in redact):
        raise _err("field_feedback.redact must be a list of words")
    return {"workspace": workspace, "project_label": label, "redact": list(redact)} if workspace else None


def _constraints(value, root: Path) -> str | None:
    """The `constraints` path, relative to the workspace with `/` separators; None when the key is absent or null.
    A mistyped or broken path stops every command instead of silently dropping the rules."""
    if value is None:
        return None
    def bad(reason: str):
        return _err(f"constraints '{value}': {reason}")
    if not isinstance(value, str) or not value.strip():
        raise bad("must be a non-empty string")
    root = Path(root).resolve()
    rel = value.replace("\\", "/").strip()
    rel_pure = Path(rel)
    if rel_pure.is_absolute() or (len(rel) >= 2 and rel[1] == ":"):   # Windows absolute, e.g. C:\ or C:/
        raise bad("must be a path relative to the workspace")
    target = (root / rel_pure).resolve()
    if target != root and root not in target.parents:
        raise bad("resolves outside the workspace")
    if not target.is_file():
        raise bad("file not found")
    try:
        text = target.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise bad(f"not readable as UTF-8: {exc}") from exc
    if not text.strip():
        raise bad("file is blank")
    return target.relative_to(root).as_posix()


def load(root: Path) -> Squad:
    """`skills.apps` from omi-setting.json; settings and profiles from omi-board (it validates them on write)."""
    from .board_client import BoardClient   # board_client imports locate_plugin from this module; lazy breaks the cycle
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
    field_feedback = _field_feedback(setting.get("field_feedback"))
    constraints = _constraints(setting.get("constraints"), root)   # before the board: a broken path stops every command
    apps = setting.get("skills", {}).get("apps", []) if isinstance(setting.get("skills"), dict) else []
    config = BoardClient(root).call("squad-config", "show")
    settings = config["settings"]
    profiles = {p["name"]: {k: p[k] for k in ("harness", "role", "model", "effort", "account")}
                for p in config["profiles"]}
    return Squad(root=root, base_branch=settings["base_branch"], max_parallel=settings["max_parallel"],
                 max_attempts=settings["max_attempts"],
                 gate_slots=settings.get("gate_slots", 2), profiles=profiles, apps=list(apps), label=label_of(str(root)),
                 field_feedback=field_feedback,
                 quality_control_docker=settings.get("quality_control_docker") == "on",
                 constraints=constraints)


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
    """Plugin root folder: env override, else the sibling folder of this checkout's omi-squad (an installed
    omi-squad has none in the plugin cache), else this workspace's install."""
    override = os.environ.get(env_var)
    if override:
        folder = Path(override)
        if not folder.is_dir():
            raise ConfigError(f"{env_var} names a folder that does not exist: {override}")
        return folder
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
