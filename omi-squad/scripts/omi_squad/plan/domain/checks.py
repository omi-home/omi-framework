"""Init checks: levels, repos and tests in Files, pure over the tasks the board returns."""
from ...shared.domain.errors import SquadError


def _pick_or_refuse(p, role: str, level: str, prefix: str) -> None:
    try:
        p.board.pick_for(role, level)
    except SquadError as exc:
        raise SquadError(f"{prefix}: {str(exc).removeprefix('omi-board: ')}") from None


def _check_levels(p, tasks: list[dict]) -> None:
    """Every task that will still run has an engineer profile of its level, and a reviewer one of its risk's level
    when medium or high risk; the plan review (review-plan) has a reviewer of level high."""
    have = {(row["role"], row["level"]) for row in p.board.profiles()}
    for task in tasks:
        if task["status"] in ("done", "cancelled"):
            continue
        for role, article, level in (("engineer", "an", task["effective_level"]),
                                     ("reviewer", "a", task["risk"])):
            if (role == "engineer" or level in ("medium", "high")) and (role, level) not in have:
                raise SquadError(f"Task {task['key']} needs {article} {role} profile of level {level}: add one in "
                                 f"Settings or 'squad-config profile add ... --level {level}'")
    if ("reviewer", "high") not in have:   # review-plan always runs at level high
        raise SquadError("the plan review needs a reviewer profile of level high: add one in Settings or "
                         "'squad-config profile add ... --level high'")
    # the profiles exist; each (role, level) must also be able to run now (account enabled, secret present, quota)
    needed = {}
    for task in tasks:
        if task["status"] not in ("done", "cancelled"):
            needed.setdefault(("engineer", task["effective_level"]), task["key"])
            if task["risk"] in ("medium", "high"):
                needed.setdefault(("reviewer", task["risk"]), task["key"])
    for (role, level), key in needed.items():
        _pick_or_refuse(p, role, level, f"cannot run Task {key}")
    _pick_or_refuse(p, "reviewer", "high", "cannot run the plan review")


def _check_repos(tasks: list[dict], plan_rel: str) -> None:
    """Every task names its repo: an item imported by an older board may have none, and init needs it for the hub."""
    for task in tasks:
        if not task["repo"]:
            raise SquadError(f"init: {task['key']} has no repo; run import-plan {plan_rel} --repo <repo>")


def _check_tests(p, plan_rel: str, tasks: list[dict]) -> None:
    """Refuse a plan whose task modifies a module that a test uses, when the task's Files (or Unaffected) miss the test:
    the test would break and the engineer may not edit it. A done or cancelled task's findings are skipped."""
    closed = {task["plan_task_number"] for task in tasks if task["status"] in ("done", "cancelled")}   # a closed task never refuses init
    files = {task["key"]: {f["path"] for f in task["files"]}
             for task in tasks if task["status"] not in ("done", "cancelled")}
    missing = []
    for repo in dict.fromkeys(task["repo"] for task in tasks):
        mine = set().union(*(files[t["key"]] for t in tasks if t["repo"] == repo
                             and t["status"] not in ("done", "cancelled")))
        missing += [f for f in p.board.files_check(plan_rel, repo)
                    if f.get("module") in mine and f["task"] not in closed]
    if missing:
        raise SquadError("\n".join([f"plan {plan_rel} has tests missing from Files:", *(f["line"] for f in missing)]))
