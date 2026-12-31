from omi_board.shared.domain.errors import BoardError

from ..ports import Ports


def adopt_item(p: Ports, key: str, *, kind=None, plugin=None) -> str:
    item = p.items.get_item(key)
    if former := p.reports.former_of(item["id"]):
        raise BoardError(f"{key} is already {former}")
    if item["plan_task_number"] is not None:
        raise BoardError(f"{key} belongs to a plan")
    if p.items.has_agent_runs(item["id"]):
        raise BoardError(f"{key} has agent runs: it stays an item")
    if p.items.child_statuses(item["id"]):
        raise BoardError(f"{key} has children: it stays an item")
    if deps := p.items.dependent_open_keys(item["id"]):
        raise BoardError(f"{key}: {deps[0]} depends on it")
    for report_key in p.reports.fixes_of(item["id"]):
        if p.reports.get(report_key)["status"] not in ("done", "dismissed"):
            raise BoardError(f"{key} fixes {report_key}: it stays an item")
    head, colon, rest = item["title"].partition(":")
    status = "done" if item["status"] == "done" else "dismissed" if item["status"] == "cancelled" else "open"
    reason = "closed before the Feedback section" if item["status"] == "cancelled" else None
    feedback = p.reports.adopt(
        item,
        kind=kind or (item["kind"] if item["kind"] in ("bug", "change") else "idea"),
        plugin=plugin if plugin is not None else (head.strip() if colon else ""),
        title=rest.strip() if colon else item["title"],
        blocked=item["priority"] in ("p0", "p1"),
        status=status, reason=reason)
    if item["parent_item_id"] is not None:
        p.items.sync_feature(item["parent_item_id"])
    return feedback
