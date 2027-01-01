"""Spec 6.7 step 7: the whole plan's review, after its full suite passes on develop."""
from .review import run_reviewer, write
from .suite_after_merge import has_related, suite_key
from ..domain.findings import new_findings
from ..domain.stops import Stop
from ..ports import Ports
from ...agents.domain.packet_text import design_feature, design_paths
from ...quality.domain.criteria import criteria_for
from ...shared.domain.errors import SquadError
from ...shared.domain.kinds import plan_feature
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad


def _record(p: Ports, key: str, state: str, findings: int | None = None) -> None:
    args = ["plan-review", key, state]
    if findings is not None:
        args += ["--findings", str(findings)]
    try:
        p.board.call(*args)
    except Exception as exc:
        p.warnings.warn(f"{key}: plan review not recorded as {state}: {exc}")


def _count_findings(p: Ports, key: str) -> int:
    text = p.runs.read(key, "review.md") or ""
    return sum(1 for severity, _ in new_findings(text) if severity != "nit")


def _suite(p: Ports, sq: Squad, repo: str, key: str) -> tuple[bool, str]:
    if has_related(p, sq, repo):
        sha = p.git.run(hub_path(sq, repo), "rev-parse", f"refs/heads/{sq.base_branch}")
        state = p.state.load(suite_key(repo))
        if state.get("sha") == sha and state.get("ok"):
            return True, ""
    return p.release_suite.full_suite(sq, repo, owner=key)


def review_plan(p: Ports, sq: Squad, plan_rel: str) -> Stop | None:
    """Spec 6.7 step 7: one quick review of the whole plan's diff, from develop at `init` to develop now."""
    tasks = p.board.tasks_of_plan(plan_rel)
    key = plan_feature(tasks)
    if key is None:
        raise SquadError(f"{plan_rel}: no imported tasks; import the plan with omi-board first")
    repo = tasks[0]["repo"] or ""
    start = p.state.load(key)["base_sha"]
    if not start:
        raise SquadError(f"{plan_rel}: no start point recorded; run 'omi_squad.py init {plan_rel}' first")
    try:
        try:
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
            criteria = [row for row in criteria_for(p.board.show(key), p.runs.read_workspace)
                        if row["source"].endswith(":Acceptance criteria")]
            if criteria:
                p.runs.write(key, "criteria.md", "".join(f"- {row['text']}\n" for row in criteria))
            else:
                p.runs.remove(key, "criteria.md")
            if p.runs.exists(key, "design"):
                p.runs.remove_tree(p.runs.path(key, "design"))
            designs = list(dict.fromkeys(design_feature(path).as_posix()
                                         for task in tasks if task.get("status") != "cancelled"
                                         for path in design_paths(task)))
            for rel in designs:
                p.runs.copy_design(key, rel)
            criteria_line = (f"The acceptance criteria: /runs/{key}/criteria.md. For each one, check that the code "
                             "does it for every variant it covers (harness, stack, system, role); one it does not "
                             "is a `bug`." if criteria else None)
            request_lines = [
                f"# Plan review: {plan_rel}", "",
                f"Repository: /ws/{repo}. Review the whole plan's change: `git diff {start}..origin/{sq.base_branch}`.",
                f"The plan: /runs/{key}/plan.md.",
                *((criteria_line,) if criteria_line else ()),
                *(f"The approved design: /runs/{key}/design/{rel.rsplit('/', 1)[-1]}/. "
                  "Compare the change with it." for rel in designs),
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
            # the gates ran only the commands their tasks touched
            ok, suite = _suite(p, sq, repo, key)
            if not ok:
                _record(p, key, "none")
                return Stop(key, "suite_fail", f"{key}: full suite fails on develop:\n{suite}")
            _record(p, key, "running")
            stop = run_reviewer(p, sq, key, request, None, level="high")
        except Exception:
            _record(p, key, "none")
            raise
        if stop is None:
            _record(p, key, "clean")
        elif stop.kind == "findings":
            _record(p, key, "open", _count_findings(p, key))
        else:
            _record(p, key, "none")
        return stop
    finally:
        p.containers.remove_group(key)   # the plan's own group: nothing waits on it
