"""Init: check the plan, push develop to the hub, mark the plan's tasks ready."""
from ...shared.domain.errors import DirtyHost, SquadError
from ...shared.domain.kinds import is_group, plan_feature
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad
from ..domain.checks import check_levels, check_repos, check_tests, needed_picks
from ..ports import Ports
from .sync import sync


def _pick_errors(p: Ports, needed: dict) -> dict:
    """The board's pick failure per (role, level) in `needed`; empty when every pick succeeds. A profile in its off
    hours or on a subscription at the quota threshold is no error: it comes back by itself, and `init` starts no run."""
    errors = {}
    for role, level in needed:
        try:
            p.board.pick_for(role, level)
        except SquadError as exc:
            text = str(exc)
            if "off hours until" not in text and "over the quota threshold" not in text:
                errors[(role, level)] = text
    return errors


def init(p: Ports, sq: Squad, plan_rel: str) -> dict:
    p.board.require_approved("plan", plan_rel)
    tasks = p.board.tasks_of_plan(plan_rel)
    check_repos(tasks, plan_rel)   # before any push
    runnable = [task for task in tasks if not is_group(task)]
    pick_errors = _pick_errors(p, needed_picks(runnable))
    check_levels(p.board.profiles(), pick_errors, runnable)   # before any push
    p.containers.ensure_daemon()
    names = p.repos.repos()
    synced, not_synced = {}, {}
    for repo in names:
        # A hub develop ahead of a clean host is simply synced; an uncommitted host cannot be,
        # and init goes on as before (push_base still refuses a diverged host).
        if p.repos.hub_exists(repo):
            before = p.git.run(sq.root / repo, "rev-parse", sq.base_branch, check=False)
            try:
                sha = sync(p, sq, repo)
            except DirtyHost as exc:
                not_synced[repo] = str(exc)
            else:
                if sha != before:   # an unchanged host is not "synced" again
                    synced[repo] = sha
    groups = {task.get("plan_task_number") for task in tasks if is_group(task)}
    findings = {repo: [f for f in p.board.files_check(plan_rel, repo) if f.get("task") not in groups]
                for repo in dict.fromkeys(task["repo"] for task in tasks)}
    check_tests(findings, plan_rel, tasks)   # after sync: the host is at develop, as the task will run
    warnings = p.repos.plan_check(plan_rel, runnable)   # before any push
    for repo in names:
        try:
            p.repos.push_base(repo)
        except SquadError:
            if repo in not_synced:   # the hub is ahead and sync could not run: say why, not "run sync"
                raise SquadError(not_synced[repo]) from None
            raise
    ready = []
    feature = plan_feature(tasks)
    if feature:
        repo = tasks[0]["repo"] or ""
        state = p.state.load(feature)
        if state["base_sha"] is None:   # develop when the plan started: the end-of-plan review diffs from here
            state["base_sha"] = p.git.run(hub_path(sq, repo), "rev-parse", sq.base_branch)
            p.state.save(feature, state)
    for task in runnable:
        if task["stage"] is None and task["status"] == "todo":
            p.board.move_stage(task["key"], "ready")
            ready.append(task["key"])
    return {"repos": names, "ready": ready, "synced": synced, "not_synced": not_synced, "warnings": warnings}
