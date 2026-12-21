"""write_skills: save the proposed skills section without touching a legacy config or git root."""
from omi_skills.shared.domain.config import LEGACY_CONFIG
from ..domain.settings_merge import _with_skills
from ..ports import ProjectTree, SettingsFile


def repo_root_error(root, tree: ProjectTree) -> str | None:
    if tree.exists(root / ".git"):
        return (f"omi-setup: {root.as_posix()} is a git repository root; install omi-framework in the "
                f"workspace folder that holds it (for example {root.parent.as_posix()})")
    return None


def write_skills(root, skills: dict, settings: SettingsFile):
    if settings.exists(root / LEGACY_CONFIG):
        raise ValueError(f"{LEGACY_CONFIG} exists; run migrate first")
    return settings.save(root, _with_skills(root, skills, settings.read(root)))
