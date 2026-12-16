"""Init: check the plan, push develop to the hub, mark the plan's tasks ready."""
from ...shared.domain.errors import SquadError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad
from ..domain.checks import check_levels, check_repos, check_tests, needed_picks
from ..ports import Ports
from .sync import sync


def _pick_errors(p: Ports, needed: dict) -> dict:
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
    pick_errors = _pick_errors(p, needed_picks(tasks))
    check_levels(p.board.profiles(), pick_errors, tasks)   # before any push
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
            except SquadError as exc:
                if "uncommitted changes" in str(exc):
                    not_synced[repo] = str(exc)
                else:
                    raise
            else:
                if sha != before:   # an unchanged host is not "synced" again
                    synced[repo] = sha
    findings = {repo: p.board.files_check(plan_rel, repo)
                for repo in dict.fromkeys(task["repo"] for task in tasks)}
    check_tests(findings, plan_rel, tasks)   # after sync: the host is at develop, as the task will run
    p.repos.plan_check(plan_rel, tasks)   # before any push
    for repo in names:
        try:
            p.repos.push_base(repo)
        except SquadError:
            if repo in not_synced:   # the hub is ahead and sync could not run: say why, not "run sync"
                raise SquadError(not_synced[repo]) from None
            raise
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
    return {"repos": names, "ready": ready, "synced": synced, "not_synced": not_synced}
