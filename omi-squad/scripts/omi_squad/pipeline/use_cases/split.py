"""Split a stopped item: its first sub-task takes over the branch, the commits and the engineer's session."""
import json
from pathlib import PurePath

from ..domain.groups import half_done
from ..domain.stops import waits_for_main
from ..ports import Ports
from ...shared.domain.errors import SquadError
from ...shared.domain.kinds import is_group
from ...shared.domain.paths import hub_path, runs_dir
from ...shared.domain.squad import Squad

RUN_FILE, MESSAGE_FILE = "run-1.json", "fix-1.md"


def _stopped_group(p: Ports, key: str) -> dict:
    """The item, when it is a half done group that waits for main; else a SquadError."""
    item = p.board.show(key)
    if not is_group(item):
        number = item.get("plan_task_number") or "<n>"
        raise SquadError(f"{key} has no sub-tasks: add them first (### Task {number}.1 in the plan, or omi_board.py "
                         f"add task \"<title>\" --parent {key} --file modify:<path>)")
    if any(row["key"] == key for row in p.board.queue("list")):
        raise SquadError(f"{key} is in the merge queue: run merge first")
    if not half_done(item):
        raise SquadError(f"{key} has no started work: its sub-tasks run as they are")
    if not waits_for_main(item):
        raise SquadError(f"{key} is running (stage {item['stage']}): wait for its stop line")
    return item


def split(p: Ports, sq: Squad, key: str) -> dict:
    """Hand the work of `key` over to its first sub-task, ready for `fix`. Every refusal is a SquadError that leaves
    both items as they were, except that work the hub never got may have been pushed to the item's own branch and a
    killed run may have got its end."""
    to = _stopped_group(p, key)["sub_tasks"][0]
    handles = []
    try:
        for name in (key, to):
            handle = p.merge_lock.lock_live(f"live-{name}")
            if handle is None:
                raise SquadError(f"another command is running {name}")
            handles.append(handle)
        item = _stopped_group(p, key)   # again: another command may have run it just before the lock
        _hand_over(p, sq, item, to)
        _clean_up(p, sq, item)
    finally:
        for handle in reversed(handles):
            p.merge_lock.unlock(handle)
    file = PurePath(runs_dir(sq, to)).relative_to(sq.root) / MESSAGE_FILE
    return {"key": key, "to": to, "branch": f"task/{to}", "file": file.as_posix()}


def _hand_over(p: Ports, sq: Squad, item: dict, to: str) -> None:
    key, hub = item["key"], hub_path(sq, item["repo"] or "")
    sub = p.board.show(to)
    if sub["status"] != "todo" or sub["stage"] not in (None, "ready"):
        raise SquadError(f"{to} has already started")
    if (sub["repo"] or "") != (item["repo"] or ""):
        raise SquadError(f"{to} is in repo {sub['repo'] or 'none'}, {key} in {item['repo'] or 'none'}: "
                         "a split stays in one repo; set the same one with "
                         f"omi_board.py edit {to} --repo {item['repo'] or 'none'}")
    p.agents.check_design(to)   # it goes on through `fix`, which never passes the check of `dispatch`
    p.agents.rescue(key)   # work that never reached the hub is part of the changed files and of the branch
    p.agents.record_runs(key)   # a run killed with the group gets its end on the group, which paid it

    commit, taken = _commit(p, hub, key), _commit(p, hub, to)
    if commit:
        changed = p.git.run(hub, "-c", "core.quotepath=false", "diff", "--no-renames", "--name-only",
                            f"{sq.base_branch}...task/{key}").splitlines()
        listed = {f["path"] for f in sub["files"]}
        missing = [path for path in changed if path not in listed]
        if missing:
            raise SquadError(f"{to} misses files that {key} changed: {', '.join(missing)}; add them to its Files")
    if taken and taken != commit:
        raise SquadError(f"task/{to} is already in the hub with other commits")
    made = False
    try:
        if commit and not taken:
            p.git.run(hub, "branch", f"task/{to}", f"task/{key}")
            made = True
        _write_run_files(p, key, to)
        p.board.call("hand-over", key, to)
    except Exception:
        if made:
            p.git.run(hub, "branch", "-D", f"task/{to}", check=False)
        for name in ("state.json", RUN_FILE, MESSAGE_FILE):
            p.runs.remove(to, name)
        raise


def _commit(p: Ports, hub: PurePath, key: str) -> str:
    """The commit of the item's branch in the hub; "" when the hub has none."""
    return p.git.run(hub, "rev-parse", "--verify", "-q", f"refs/heads/task/{key}", check=False)


def _write_run_files(p: Ports, key: str, to: str) -> None:
    """The sub-task's run folder as if it had stopped with a question: the next `fix` resumes the item's session on
    its profile and costs no attempt, and `gate` goes on to the review."""
    group, state = p.state.load(key), p.state.load(to)
    for name in ("engineer_session", "engineer_session_harness", "base_sha"):
        state[name] = group[name]
    for name in ("named_profile", "excused_files"):
        if group.get(name):
            state[name] = group[name]
    state["last_stop"], state["stage_before_wait"] = "needs_decision", "running"
    last = p.agents.last_run(key, "engineer")
    if last:
        p.runs.write(to, RUN_FILE, json.dumps({"meta": last, "stdout": ""}))
        state["recorded"] = [RUN_FILE]   # the run's cost stays on the item that paid it
    p.state.save(to, state)
    findings = ""
    if group.get("last_stop") in ("findings", "max_attempts") and p.runs.exists(key, "review.md"):
        findings = (f"- The last review of {key} had findings: read /runs/{key}/review.md and fix each one that is "
                    f"still open and in the Files of your task.\n")
    p.runs.write(to, MESSAGE_FILE,
                 f"{key} was split into sub-tasks. You go on with the first one, {to}, in the same session.\n\n"
                 f"- Read /runs/{to}/task.md: it is your task now. Leave the other parts of {key} alone.\n"
                 f"- Your commits are on the branch task/{to}. Keep them.\n"
                 f"- The report goes to /runs/{to}/report.md.\n{findings}")


def _clean_up(p: Ports, sq: Squad, item: dict) -> None:
    """Remove what the item no longer needs; the work has been handed over, so a failure is only a warning."""
    key, hub = item["key"], hub_path(sq, item["repo"] or "")
    try:
        state = p.state.load(key)
        # Forgotten first: a later cleanup of the group would delete the transcript the sub-task goes on with.
        state["engineer_session"] = state["reviewer_session"] = None
        p.state.save(key, state)
        p.containers.remove_group(key)
        if _commit(p, hub, key):
            p.git.run(hub, "branch", "-D", f"task/{key}")
    except Exception as exc:
        p.warnings.warn(f"{key}: not cleaned up after the split: {exc}")
