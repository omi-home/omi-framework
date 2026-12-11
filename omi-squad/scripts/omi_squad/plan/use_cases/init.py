"""Init: check the plan, push develop to the hub, mark the plan's tasks ready."""
from ...shared.domain.errors import SquadError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad
from ..domain.checks import check_levels, check_repos, check_tests
from ..ports import Ports


def _pick_error(p: Ports, needed: list[tuple[str, str]]) -> dict:
    """The board's pick failure per (role, level) in `needed`; empty when every pick succeeds."""
    errors = {}
    for role, level in needed:
        try:
            p.board.pick_for(role, level)
        except SquadError as exc:
            errors[(role, level)] = str(exc)
    return errors


def init(p: Ports, sq: Squad, plan_rel: str) -> dict:
    p.board.require_approved("plan", plan_rel)
    tasks = p.board.tasks_of_plan(plan_rel)
    check_repos(tasks, plan_rel)   # before any push
    needed = []
    for task in tasks:
        if task["status"] not in ("done", "cancelled"):
            needed.append(("engineer", task["effective_level"]))
            if task["risk"] in ("medium", "high"):
                needed.append(("reviewer", task["risk"]))
    needed.append(("reviewer", "high"))
    pick_errors = _pick_error(p, dict.fromkeys(needed))
    check_levels(p.board.profiles(), pick_errors, tasks)   # before any push
    findings = {repo: p.board.files_check(plan_rel, repo)
                for repo in dict.fromkeys(task["repo"] for task in tasks)}
    check_tests(findings, plan_rel, tasks)   # before any push
    p.repos.plan_check(plan_rel, tasks)   # before any push
    p.containers.ensure_daemon()
    names = p.repos.repos()
    for repo in names:
        p.repos.push_base(repo)
    ready = []
    if tasks and tasks[0]["parent"]:
        feature, repo = tasks[0]["parent"], tasks[0]["repo"] or ""
        state = p.state.load(feature)
        if state["base_sha"] is None:   # develop when the plan started: the end-of-plan review diffs from here
            state["base_sha"] = p.git.run(hub_path(sq, repo), "rev-parse", sq.base_branch)
            p.state.save(feature, state)
    for task in tasks:
        if task["stage"] is None and task["status"] == "todo":
            p.board.move_stage(task["key"], "ready")
            ready.append(task["key"])
    return {"repos": names, "ready": ready}
