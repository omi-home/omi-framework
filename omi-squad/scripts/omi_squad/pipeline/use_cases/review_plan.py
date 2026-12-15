"""Spec 6.7 step 7: the whole plan's review, after its full suite passes on develop."""
from .review import _run_reviewer, _write
from ..domain.stops import Stop
from ..ports import Ports
from ...shared.domain.errors import SquadError
from ...shared.domain.paths import runs_dir
from ...shared.domain.squad import Squad


def review_plan(p: Ports, sq: Squad, plan_rel: str) -> Stop | None:
    """Spec 6.7 step 7: one quick review of the whole plan's diff, from develop at `init` to develop now."""
    tasks = p.board.tasks_of_plan(plan_rel)
    if not tasks or not tasks[0]["parent"]:
        raise SquadError(f"{plan_rel}: no imported tasks; import the plan with omi-board first")
    key, repo = tasks[0]["parent"], tasks[0]["repo"] or ""
    start = p.state.load(key)["base_sha"]
    if not start:
        raise SquadError(f"{plan_rel}: no start point recorded; run 'omi_squad.py init {plan_rel}' first")
    p.containers.remove_group(key)   # a stale group of an earlier interrupted review-plan goes first
    folder = runs_dir(sq, key)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "review.md").unlink(missing_ok=True)
    (folder / "plan.md").write_bytes((sq.root / plan_rel).read_bytes())   # the plan lives in the workspace
    request = _write(sq, key, "review-request.md", "\n".join([
        f"# Plan review: {plan_rel}", "",
        f"Repository: /ws/{repo}. Review the whole plan's change: `git diff {start}..origin/{sq.base_branch}`.",
        f"The plan: /runs/{key}/plan.md.",
        f"Every task passed its gate and the full suite passes on {sq.base_branch}: look for what crosses tasks.", "",
        f"Write /runs/{key}/review.md in the review skill's quick format, one finding per line:",
        "`<file>:L<a>[-<b>]: <bug|risk|nit|q>: <text>`, or `No findings.`"]) + "\n")
    try:
        # the gates ran only the commands their tasks touched
        ok, suite = p.release_suite.full_suite(sq, repo, owner=key)
        if not ok:
            return Stop(key, "suite_fail", f"{key}: full suite fails on develop:\n{suite}")
        return _run_reviewer(p, sq, key, request, None, level="high")
    finally:
        p.containers.remove_group(key)   # the plan's own group: nothing waits on it
