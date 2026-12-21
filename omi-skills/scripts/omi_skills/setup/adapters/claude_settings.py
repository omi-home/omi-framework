"""ClaudeSettings: JSON settings, skills and the files setup migrates."""
import json
import os
from pathlib import Path

from ..domain.skill_jobs import JOB_PATTERNS, NOT_FOR, _frontmatter


def _skills_in(folder: Path) -> list[dict]:
    out = []
    for md in sorted(folder.glob("*/SKILL.md")):
        meta = _frontmatter(_read(md))
        name = meta.get("name") or md.parent.name
        # "Not for: planning, debugging" names jobs the skill does NOT do.
        text = f"{name} {NOT_FOR.split(meta.get('description', ''))[0]}"
        out.append({"name": name, "jobs": [j for j, p in JOB_PATTERNS.items() if p.search(text)]})
    return out


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="ignore")
    except OSError:
        return ""


def _load_json(path: Path) -> dict:
    try:
        data = json.loads(_read(path) or "{}")
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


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


class ClaudeSettings:
    def read_json(self, path) -> dict:
        return _load_json(path)

    def skills_in(self, folder) -> list[dict]:
        return _skills_in(folder)

    def synced_dirs(self, claude) -> dict:
        return _synced_dirs(claude)

    def same_path(self, a, b) -> bool:
        return _same_path(a, b)

    def strict(self, path) -> dict:
        return _strict_settings(path)

    def write_json(self, path, data: dict) -> None:
        _write_json(path, data)

    def path(self, value):
        return Path(value)
