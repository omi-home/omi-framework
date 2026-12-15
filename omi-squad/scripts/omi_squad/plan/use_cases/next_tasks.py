"""Next: the tasks ready to run (deps done, files not locked by another item)."""
from ...shared.domain.kinds import TASK_KINDS
from ...shared.domain.squad import Squad
from ..ports import Ports


def next_tasks(p: Ports, sq: Squad) -> list[dict]:
    items = p.board.call("list")
    status = {i["key"]: i["status"] for i in items}
    held = {(lock["repo"] or "", lock["path"]): lock["key"] for lock in p.board.call("locks")}
    found = []
    for item in items:
        if item["kind"] not in TASK_KINDS or item["stage"] != "ready" or item["status"] != "todo":
            continue
        if any(status.get(dep) != "done" for dep in item["depends_on"]):
            continue
        if any(held.get((item["repo"] or "", f["path"]), item["key"]) != item["key"] for f in item["files"]):
            continue
        found.append({"key": item["key"], "title": item["title"], "level": item["effective_level"]})
    return found
