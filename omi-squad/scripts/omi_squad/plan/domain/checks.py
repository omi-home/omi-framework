"""Init checks: levels, repos and tests in Files, pure decisions over plain data (no board calls)."""
from ...shared.domain.errors import SquadError


def needed_picks(tasks: list[dict]) -> dict:
    """(role, level) -> refusal prefix for every profile that must be able to run now: each open task's engineer
    (its effective level) and, for medium/high risk, its reviewer, plus the plan review's reviewer of level high."""
    needed = {}
    for task in tasks:
        if task["status"] not in ("done", "cancelled"):
            needed.setdefault(("engineer", task["effective_level"]), f"cannot run Task {task['key']}")
            if task["risk"] in ("medium", "high"):
                needed.setdefault(("reviewer", task["risk"]), f"cannot run Task {task['key']}")
    needed.setdefault(("reviewer", "high"), "cannot run the plan review")
    return needed


def pick_or_refuse(pick_errors: dict, needed: dict) -> None:
    """Refuse when a (role, level) pick fails: `pick_errors` maps (role, level) to the board's error message."""
    for (role, level), prefix in needed.items():
        if (role, level) in pick_errors:
            raise SquadError(f"{prefix}: {str(pick_errors[(role, level)]).removeprefix('omi-board: ')}")


def check_levels(profiles: list[dict], pick_errors: dict, tasks: list[dict]) -> None:
    """Every task that will still run has an engineer profile of its level, and a reviewer one of its risk's level
    when medium or high risk; the plan review (review-plan) has a reviewer of level high. `pick_errors` holds the
    board's pick failure per (role, level) that cannot run now."""
    have = {(row["role"], row["level"]) for row in profiles}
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
    pick_or_refuse(pick_errors, needed_picks(tasks))


def check_repos(tasks: list[dict], plan_rel: str) -> None:
    """Every task names its repo: an item imported by an older board may have none, and init needs it for the hub."""
    for task in tasks:
        if not task["repo"]:
            raise SquadError(f"init: {task['key']} has no repo; run import-plan {plan_rel} --repo <repo>")


def check_tests(findings_by_repo: dict, plan_rel: str, tasks: list[dict]) -> None:
    """Refuse a plan whose task modifies a module that a test uses, when the task's Files (or Unaffected) miss the test:
    the test would break and the engineer may not edit it. A done or cancelled task's findings are skipped.
    `findings_by_repo` maps each repo to its `files_check` findings."""
    closed = {task["plan_task_number"] for task in tasks if task["status"] in ("done", "cancelled")}   # a closed task never refuses init
    files = {task["key"]: {f["path"] for f in task["files"]}
             for task in tasks if task["status"] not in ("done", "cancelled")}
    missing = []
    for repo in dict.fromkeys(task["repo"] for task in tasks):
        mine = set().union(*(files[t["key"]] for t in tasks if t["repo"] == repo
                             and t["status"] not in ("done", "cancelled")))
        missing += [f for f in findings_by_repo.get(repo, [])
                    if f.get("module") in mine and f["task"] not in closed]
    if missing:
        raise SquadError("\n".join([f"plan {plan_rel} has tests missing from Files:", *(f["line"] for f in missing)]))
