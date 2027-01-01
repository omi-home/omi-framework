"""The squad settings: their words, defaults and ranges."""
from ...shared.domain.errors import BoardError

DEFAULTS = {"runner": "docker", "base_branch": "develop", "max_parallel": 2, "max_attempts": 2, "quota_threshold": 90,
            "quota_stop": "off", "account_pick": "priority", "gate_slots": 2, "quota_refresh_minutes": 10,
            "quality_control_docker": "off"}
PICK_MODES = ("priority", "least_used", "round_robin")
INT_SETTINGS = {"max_parallel": (1, None), "max_attempts": (1, None), "quota_threshold": (1, 100), "gate_slots": (1, 8),
                "quota_refresh_minutes": (0, 1440)}
IMPORT_SETTINGS = {"runner": "runner", "baseBranch": "base_branch", "maxParallel": "max_parallel",
                   "maxAttempts": "max_attempts"}


def check_setting(key, value) -> str:
    """The text to store for `key`/`value`, or a BoardError naming the rule it breaks."""
    if key not in DEFAULTS:
        raise BoardError(f"unknown setting '{key}': use one of {', '.join(DEFAULTS)}")
    text = str(value).strip()
    if key == "runner" and text != "docker":
        raise BoardError(f"runner '{text}' must be docker")
    if key == "base_branch" and not text:
        raise BoardError("base_branch cannot be empty")
    if key == "account_pick" and text not in PICK_MODES:
        raise BoardError(f"account_pick '{text}' must be one of {', '.join(PICK_MODES)}")
    if key in ("quality_control_docker", "quota_stop") and text not in ("on", "off"):
        raise BoardError(f"{key} '{text}' must be on or off")
    if key in INT_SETTINGS:
        low, high = INT_SETTINGS[key]
        if not text.isdecimal() or int(text) < low or (high is not None and int(text) > high):
            limits = f"{low}..{high}" if high is not None else f"≥ {low}"
            raise BoardError(f"{key} '{text}' must be a whole number {limits}")
        text = str(int(text))
    return text
