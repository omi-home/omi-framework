"""Rescue what a killed host command left: push the work in the task's container, record the run it was watching."""
import json

from ...shared.domain.squad import Squad
from ..ports import Ports
from .agent_run import RUNNING_FILE, numbered_file


def rescue(p: Ports, sq: Squad, key: str) -> None:
    """Push the engineer's unpushed work from the task's work volume, then close the killed run as a hung one, so
    `collect` ends its row and reads its report. The work lives on the volume: an image rebuild may have removed
    every container that mounts it."""
    names = p.containers.work_containers(key) or [p.containers.ensure(key, "rescue", home=None, work=True)]
    for name in names:   # the agent outlives the host command: it may still be writing
        p.containers.stop(name)
    repo = p.board.show(key)["repo"] or ""
    try:
        p.containers.start(names[0])   # the volume is shared: any of them sees the work
        done = p.jobs.job(names[0], "slot_job", "rescue", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                          "--base", sq.base_branch, "--message", f"chore: leftovers of {key}")
        if done["pushed"]:
            p.files.write(key, "finish.json", json.dumps(done))
        running = p.files.read(key, RUNNING_FILE)
        meta = json.loads(running) if running is not None else {}
        if meta.get("role") == "engineer":
            p.files.write(key, numbered_file(p, key, "run", ".json"),
                          json.dumps({"meta": meta, "stdout": "", "timed_out": True}))
            p.files.remove(key, RUNNING_FILE)
    finally:
        p.containers.stop(names[0])
