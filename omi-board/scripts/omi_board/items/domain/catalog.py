from omi_board.shared.domain.errors import BoardError

KINDS = ("epic", "feature", "nfr", "change", "task", "bug", "chore")
KIND_TAG = {"epic": "Epic", "feature": "FR", "nfr": "NFR", "change": "CR", "task": "Task", "bug": "Bug", "chore": "Chore"}
EPIC_CHILD_KINDS = ("feature", "nfr", "change")
STATUSES = ("todo", "in_progress", "in_review", "done", "blocked", "cancelled")
STAGES = ("ready", "running", "gate", "review", "merging", "done", "fixing", "waiting")
PRIORITIES = ("p0", "p1", "p2", "p3")
RISKS = ("low", "medium", "high")
LEVELS = ("low", "medium", "high")
FILE_ACTIONS = ("create", "modify", "test")
STAGE_STATUS = {"ready": "todo", "running": "in_progress", "fixing": "in_progress", "gate": "in_review", "review": "in_review", "merging": "in_review", "done": "done"}
LINK_KINDS = ("spec", "plan", "design", "branch", "pr")
_FIELDS = {"title": ("title", None), "body": ("body", None), "priority": ("priority", PRIORITIES), "risk": ("risk", RISKS), "level": ("level", LEVELS), "estimate": ("estimate", None), "repo": ("repo_path", None), "assignee": ("assignee", None), "status": ("status", STATUSES), "stage": ("stage", STAGES), "parent": ("parent_item_id", None), "milestone": ("milestone_id", None)}
_NOT_NULL = {"title", "body", "priority", "status"}

def check_value(field: str, value, allowed) -> None:
    if value is not None and allowed and value not in allowed:
        raise BoardError(f"{field} '{value}' must be one of {'|'.join(allowed)}")

def effective_level(level, risk) -> str:
    return level or risk or "low"

def tagged(kind: str, title: str) -> str:
    return f"[{KIND_TAG.get(kind, kind)}] {title}"
