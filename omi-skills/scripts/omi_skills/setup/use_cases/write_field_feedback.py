"""write_field_feedback: add the field_feedback section to the workspace settings."""
from omi_skills.shared.domain.config import SETTINGS_PATH
from ..ports import SettingsFile

BOARD_DB = ".omi/board/board.db"


def write_field_feedback(root, workspace, project_label: bool, redact: list[str], settings: SettingsFile):
    """The section is added once; the workspace must hold a board and must not be the root itself."""
    existing = settings.read(root) or {}
    if "field_feedback" in existing:
        raise ValueError(f"{SETTINGS_PATH} already has a field_feedback section, not overwritten")
    if workspace.as_posix().rstrip("/") == root.as_posix().rstrip("/"):
        raise ValueError("the framework workspace must be another folder than this project's root")
    if not settings.exists(workspace / BOARD_DB):
        raise ValueError(f"{workspace.as_posix()} has no {BOARD_DB}")
    section = {"workspace": workspace.as_posix(), "project_label": project_label, "redact": list(redact)}
    return settings.save(root, {"version": 1, **existing, "field_feedback": section})
