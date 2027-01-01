"""The default profiles a fresh board reads, and the words a profile uses."""
PROFILE_KEYS = ("name", "role", "harness", "model", "effort", "account", "level", "position", "enabled", "off_hours")
DEFAULT_PROFILES = [
    {"name": "engineer", "role": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
     "account": None, "level": "medium", "position": 1, "enabled": False, "off_hours": None},
    {"name": "engineer-deep", "role": "engineer", "harness": "claudecode", "model": "opus", "effort": "high",
     "account": None, "level": "high", "position": 1, "enabled": False, "off_hours": None},
    {"name": "reviewer", "role": "reviewer", "harness": "claudecode", "model": "opus", "effort": "high",
     "account": None, "level": "high", "position": 1, "enabled": False, "off_hours": None},
    {"name": "reviewer-medium", "role": "reviewer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
     "account": None, "level": "medium", "position": 1, "enabled": False, "off_hours": None},
    {"name": "engineer-low", "role": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "low",
     "account": None, "level": "low", "position": 1, "enabled": False, "off_hours": None},
]
QUALITY_CONTROL_PROFILE = {"name": "quality-control-engineer", "role": "quality-control-engineer",
                          "harness": "claudecode", "model": "opus", "effort": "high", "account": None,
                          "level": "high", "position": 1, "enabled": False, "off_hours": None}
ROLES = ("engineer", "reviewer", "quality-control-engineer")
REQUIRED_ROLES = ("engineer", "reviewer")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
