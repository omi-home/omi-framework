"""Add a skills section to an existing settings file, without dropping other modules' sections."""
from omi_skills.shared.domain.config import SETTINGS_PATH, SETTINGS_VERSION


def _with_skills(root, skills: dict, existing: dict | None) -> dict:
    """The settings file with `skills` added, every other module's section kept."""
    existing = existing or {}
    if "skills" in existing:
        raise ValueError(f"{SETTINGS_PATH} already has a skills section, not overwritten")
    return {"version": SETTINGS_VERSION, **existing, "skills": skills}
