"""Add a skills section to an existing settings file, without dropping other modules' sections."""
from omi_skills.shared.domain.config import SETTINGS_PATH, SETTINGS_VERSION


def _with_skills(root, skills: dict, existing: dict | None) -> dict:
    """The settings file with `skills` added, every other module's section kept.
    A section with an empty app list gets `apps` filled in, and `verify` when it has no command."""
    existing = existing or {}
    if "skills" in existing:
        old = existing["skills"]
        if not isinstance(old, dict) or old.get("apps") != []:
            raise ValueError(f"{SETTINGS_PATH} already has a skills section, not overwritten")
        verify = old.get("verify") or skills.get("verify")
        skills = {**old, "apps": skills["apps"], **({} if verify is None else {"verify": verify})}
    return {"version": SETTINGS_VERSION, **existing, "skills": skills}
