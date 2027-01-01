from ...shared.domain.errors import BoardError
from ..domain.catalog import TASK_KINDS
from ..domain.catalog import check_parent as check_catalog_parent
from ..domain.groups import is_group, running
from ..ports import Ports
from .dependencies import check_cycle


def _check_parent_state(p: Ports, parent_row, skip_closed: bool = False) -> None:
    key = parent_row["key"]
    if running(parent_row["stage"], parent_row["status"]):
        raise BoardError(f"{key} is running (stage {parent_row['stage']}): wait for its stop line, "
                         "then add the sub-tasks")
    if p.items.queue_state(parent_row["id"]) is not None:
        raise BoardError(f"{key} is in the merge queue: run merge first")
    group = is_group(parent_row["kind"], p.items.child_statuses(parent_row["id"]))
    if not skip_closed and (parent_row["status"] == "cancelled"
                            or (parent_row["status"] == "done" and not group)):
        raise BoardError(f"{key} is {parent_row['status']}: it cannot be split; add an item beside it")
    if (not group and parent_row["stage"] in (None, "ready")
            and p.items.has_own_runs(parent_row["id"])):
        raise BoardError(f"{key} has started work and waits to run again: "
                         "run it to its next stop, then add the sub-tasks")


def _check_cycle(p: Ports, parent_row, item, deps, moved=None) -> None:
    check_cycle(p, parent_row["id"], item["id"], moved)
    for dep in deps:
        check_cycle(p, item["id"], dep, moved)


def check(p: Ports, kind: str, parent_row, item=None) -> None:
    check_catalog_parent(kind, parent_row)
    if parent_row is None or parent_row["kind"] not in TASK_KINDS:
        return
    key = parent_row["key"]
    if kind != "task":
        raise BoardError(f"a {kind} cannot be in {key}: a task, bug or chore holds only tasks")
    if parent_row["parent_item_id"] is not None:
        grand = p.items.get_item(p.items.key_of(parent_row["parent_item_id"]))
        if grand["kind"] in TASK_KINDS:
            raise BoardError(f"{key} is a sub-task of {grand['key']}: only one level is allowed")
    if item is not None and p.items.child_statuses(item["id"]):
        raise BoardError(f"{item['key']} has sub-tasks: only one level is allowed")
    _check_parent_state(p, parent_row)
    if item is not None:
        moved = (item["id"], item["parent_item_id"], parent_row["id"])
        _check_cycle(p, parent_row, item, p.items.dependencies(parent_row["id"]), moved)


def check_repo(name: str, repo: str | None, parent_row) -> None:
    # shortcut: only a changing parent or a new sub-task is checked, so a repo changed by hand can still
    # differ from its group's; omi-squad's split refuses it then
    if parent_row is None or parent_row["kind"] not in TASK_KINDS:
        return
    if (repo or "") == (parent_row["repo_path"] or ""):
        return
    raise BoardError(
        f"{name} is in repo {repo or 'none'}, {parent_row['key']} in "
        f"{parent_row['repo_path'] or 'none'}: a sub-task works in the repo of its group; "
        "give both the same --repo")


def check_reopen(p: Ports, item) -> None:
    parent_id = item["parent_item_id"]
    if parent_id is None:
        return
    parent_row = p.items.get_item(p.items.key_of(parent_id))
    if parent_row["kind"] not in TASK_KINDS:
        return
    _check_parent_state(p, parent_row, skip_closed=True)
    deps = list(dict.fromkeys(
        p.items.dependencies(parent_row["id"]) + p.items.dependencies(item["id"])))
    _check_cycle(p, parent_row, item, deps)
