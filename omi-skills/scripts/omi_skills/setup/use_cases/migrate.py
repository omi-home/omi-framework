"""migrate: legacy config and state into .omi, through a settings port."""
import json

from omi_skills.shared.domain.config import LEGACY_CONFIG, LEGACY_STATE_DIR, SETTINGS_PATH, STATE_DIR
from ..domain.settings_merge import _with_skills
from ..ports import SettingsFile

STATE_FILES = ("state.json", "stop-guard", "baseline.json")


def migrate(root, files: SettingsFile) -> list[str]:
    """Legacy config and state → .omi/. Every check runs before the first file is touched."""
    legacy = root / LEGACY_CONFIG
    if not files.is_file(legacy):
        raise ValueError("nothing to migrate")
    try:
        skills = json.loads(files.read_text(legacy))
    except json.JSONDecodeError as e:
        raise ValueError(f"{LEGACY_CONFIG}: invalid JSON ({e.msg}, line {e.lineno})") from None
    existing = files.read(root)
    # _with_skills fills a section with no apps; here that would drop the legacy file's other keys.
    if "skills" in (existing or {}):
        raise ValueError(f"{SETTINGS_PATH} already has a skills section, not overwritten")
    files.save(root, _with_skills(root, skills, existing))
    done = [f"moved {LEGACY_CONFIG} -> {SETTINGS_PATH} (skills)"]
    old = root / LEGACY_STATE_DIR
    for name in STATE_FILES:
        if files.is_file(old / name):
            files.mkdir(root / STATE_DIR)
            files.replace(old / name, root / STATE_DIR / name)
            done.append(f"moved {LEGACY_STATE_DIR}/{name} -> {STATE_DIR}/{name}")
    files.unlink(legacy)
    files.unlink(old / ".gitignore", missing_ok=True)
    left = files.rmdir(old)
    if left == "removed":
        done.append(f"removed {LEGACY_STATE_DIR}/")
    elif left == "kept":
        done.append(f"kept {LEGACY_STATE_DIR}/ (holds files omi-skills does not know)")
    return done
