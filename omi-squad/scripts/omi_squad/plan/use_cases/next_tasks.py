"""Next: the tasks ready to run (deps done, files not locked by another item)."""
from ...shared.domain.kinds import TASK_KINDS, is_group
from ...shared.domain.squad import Squad
from ..ports import Ports


def next_tasks(p: Ports, sq: Squad, plan_rel: str | None = None) -> list[dict]:
    items = p.board.call("list")
    status = {i["key"]: i["status"] for i in items}   # full list: a dep may live outside the plan
    if plan_rel is not None:   # `list` returns links, so no second board call is needed
        link = {"kind": "plan", "target": plan_rel}
        items = [i for i in items if link in i.get("links", [])]
    held = {(lock["repo"] or "", lock["path"]): lock["key"] for lock in p.board.call("locks")}
    found = []
    for item in items:
        if item["kind"] not in TASK_KINDS or item["stage"] != "ready" or item["status"] != "todo":
            continue
        if is_group(item) or item.get("waits_for"):
            continue
        if any(status.get(dep) != "done" for dep in item["depends_on"]):
            continue
        if any(held.get((item["repo"] or "", f["path"]), item["key"]) != item["key"]
               for f in item["files"] if not f.get("run_only")):
            continue
        found.append({"key": item["key"], "title": item["title"], "level": item["effective_level"]})
    return found
