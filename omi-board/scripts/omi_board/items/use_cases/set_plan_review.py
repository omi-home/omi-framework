from ..domain.catalog import EPIC_CHILD_KINDS
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError

_STATES = ("running", "open", "clean")


def _label(state, findings):
    if state is None:
        return None
    if state == "open" and findings is not None:
        return f"open ({findings} findings)"
    return state


def set_plan_review(p: Ports, key: str, state: str | None, findings: int | None, actor: str) -> list[str]:
    item = p.items.get_item(key)
    if item["kind"] not in EPIC_CHILD_KINDS or item["plan_path"] is None:
        raise BoardError(f"{key} has no plan")
    if state is not None and state not in _STATES:
        raise BoardError(f"plan review '{state}' must be one of {'|'.join(_STATES)}|none")
    if findings is not None and (not isinstance(findings, int) or isinstance(findings, bool) or findings < 0):
        raise BoardError("plan review findings must be a whole number of 0 or more")
    if state == "open" and findings is None:
        raise BoardError("an open plan review needs --findings N")
    if state != "open" and findings is not None:
        raise BoardError("--findings applies only to an open plan review")
    old_state, old_findings = item["plan_review"], item["plan_review_findings"]
    if old_state == state and old_findings == findings:
        return []
    changes = {}
    if old_state != state:
        changes["plan_review"] = state
    if old_findings != findings:
        changes["plan_review_findings"] = findings
    p.items.log_event(item["id"], actor, "plan_review", _label(old_state, old_findings), _label(state, findings))
    p.items.update_item(item["id"], changes)
    return ["plan_review"]
