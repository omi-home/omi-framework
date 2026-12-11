"""Init: check the plan, push develop to the hub, mark the plan's tasks ready."""
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad
from ..domain.checks import _check_levels, _check_repos, _check_tests
from ..ports import Ports


def init(p: Ports, sq: Squad, plan_rel: str) -> dict:
    p.board.require_approved("plan", plan_rel)
    tasks = p.board.tasks_of_plan(plan_rel)
    _check_repos(tasks, plan_rel)   # before any push
    _check_levels(p, tasks)   # before any push
    _check_tests(p, plan_rel, tasks)   # before any push
    p.repos.plan_check(sq, plan_rel, tasks)   # before any push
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
