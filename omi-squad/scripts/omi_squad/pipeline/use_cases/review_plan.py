"""Spec 6.7 step 7: the whole plan's review, after its full suite passes on develop."""
from .review import run_reviewer, write
from ..domain.stops import Stop
from ..ports import Ports
from ...shared.domain.errors import SquadError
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
    p.runs.remove(key, "review.md")
    plan = p.runs.read_workspace(plan_rel)   # the plan lives in the workspace
    if plan is None:
        raise SquadError(f"{plan_rel}: no such plan file")
    constraints = None
    if sq.constraints:
        constraints = p.runs.read_workspace(sq.constraints)
        if constraints is None:
            raise SquadError(f"{sq.constraints}: no such constraints file")
        p.runs.write(key, "constraints.md", constraints)
    else:
        p.runs.remove(key, "constraints.md")
    p.runs.write(key, "plan.md", plan)
    request_lines = [
        f"# Plan review: {plan_rel}", "",
        f"Repository: /ws/{repo}. Review the whole plan's change: `git diff {start}..origin/{sq.base_branch}`.",
        f"The plan: /runs/{key}/plan.md.",
    ]
    if constraints is not None:
        request_lines += [
            "The project's constraints: /runs/{}/constraints.md.".format(key),
            "The Project Constraints and Global Constraints bind this plan: a break of one is a `risk`; "
            "where the two contradict each other, write a `q` that quotes both lines. A `q` never carries the "
            "`outside Files:` marker.",
        ]
    request_lines += [
        f"Every task passed its gate and the full suite passes on {sq.base_branch}: look for what crosses tasks.", "",
        f"Write /runs/{key}/review.md in the review skill's quick format, one finding per line:",
        "`<file>:L<a>[-<b>]: <bug|risk|nit|q>: <text>`, or `No findings.`",
    ]
    request = write(p, key, "review-request.md", "\n".join(request_lines) + "\n")
    try:
        # the gates ran only the commands their tasks touched
        ok, suite = p.release_suite.full_suite(sq, repo, owner=key)
        if not ok:
            return Stop(key, "suite_fail", f"{key}: full suite fails on develop:\n{suite}")
        return run_reviewer(p, sq, key, request, None, level="high")
    finally:
        p.containers.remove_group(key)   # the plan's own group: nothing waits on it
