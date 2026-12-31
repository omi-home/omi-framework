"""review-draft <plan>: the script checks, then an independent reviewer on the plan's text, recorded on the board."""
from ..domain.draft_request import finding_line, plain_findings, request, task_numbers, unreadable
from ..ports import Board, Ports
from ...pipeline.domain.findings import new_findings
from ...pipeline.domain.stops import Stop
from ...shared.domain.errors import InfraError, SquadError
from ...shared.domain.squad import Squad

LABEL = "plan-review"


def _chore_key(board: Board, repo: str) -> str:
    """Find or create the standing chore the plan reviews of a repo run on: a draft has no items yet."""
    title = f"Plan reviews of {repo}"
    for item in board.call("list", "--repo", repo):
        if item.get("kind") == "chore" and item.get("title") == title:
            return item["key"]
    key = board.call("add", "chore", title, "--repo", repo, "--level", "medium")["key"]
    board.call("label", key, LABEL)
    return key


def _script_checks(p: Ports, plan_rel: str, repo: str) -> tuple[list[str], list[str]]:
    """The lines to fix of files-check and of the plan check, without those of closed tasks; the size warnings."""
    checked = p.board.call("files-check", plan_rel, "--repo", repo)
    tasks = p.board.tasks_of_plan(plan_rel)
    closed = {t["plan_task_number"] for t in tasks if t["status"] in ("done", "cancelled")}
    lines = [f["line"] for f in checked["missing"] if f["task"] not in closed]
    if tasks:   # plan_check looks only at the numbers it gets: a task not imported yet needs its own entry
        imported = {t["plan_task_number"] for t in tasks}
        tasks = tasks + [{"repo": repo, "status": "todo", "plan_task_number": n}
                         for n in task_numbers(p.runs.read_workspace(plan_rel) or "") if n not in imported]
    try:
        check_warnings = p.repos.plan_check(plan_rel, tasks or [{"repo": repo, "status": "todo"}])
    except SquadError as exc:
        lines.append(str(exc))
        check_warnings = []
    return lines, checked["warnings"] + check_warnings


def _findings_stop(plan_rel: str, findings: list[dict]) -> Stop:
    head = (f"{len(findings)} to answer in a file, one line each: "
            "'<number>: fixed' or '<number>: rejected: <reason>'")
    return Stop(plan_rel, "findings", "\n".join([head, *map(finding_line, findings)]))


def review_draft(p: Ports, sq: Squad, plan_rel: str, repo: str, answers: str | None = None) -> tuple[Stop, list[str]]:
    """Returns the stop, whose key is the plan's path, and the size warnings. `answers` is the text of the answers
    file."""
    lines, warnings = _script_checks(p, plan_rel, repo)
    if lines:
        return Stop(plan_rel, "plan_check", "\n".join(lines)), warnings
    key = _chore_key(p.board, repo)
    handle = p.locks.lock_live(f"live-{key}")
    if handle is None:
        raise SquadError(f"{repo}: a plan review of this repo is already running; wait for its stop line")
    cleanup_warnings: list[str] = []
    try:
        if answers is not None:
            p.board.call("doc", "review-answer", plan_rel, "--from", "-", stdin=answers)
        shown = p.board.call("doc", "review-show", plan_rel)
        if shown["next"] == "none":
            stop = Stop(plan_rel, "reviewed", shown["state"])
        elif shown["next"] == "answer":
            stop = _findings_stop(plan_rel, shown["findings"])
        else:
            try:
                stop = _run(p, sq, plan_rel, repo, key, shown)
            finally:
                # each step runs although the one before it failed
                for step in (lambda: p.containers.remove_group(key), lambda: p.board.move_stage(key, "done")):
                    try:
                        step()
                    except (SquadError, InfraError) as exc:
                        cleanup_warnings.append(f"cleanup after the review failed: {exc}")
    finally:
        p.locks.unlock(handle)
    return stop, warnings + cleanup_warnings


def _run(p: Ports, sq: Squad, plan_rel: str, repo: str, key: str, shown: dict) -> Stop:
    """The reviewer's run, under the chore's live lock, on the version of the plan that `shown` names."""
    round_ = 2 if shown["next"] == "round2" else 1
    version = str(shown["version"])
    p.images.ensure_image()
    p.repos.push_base(repo)
    p.containers.remove_group(key)   # what a killed run left
    p.runs.remove(key, "review.md")
    _write_files(p, sq, plan_rel, repo, key, shown, round_)
    p.board.move_stage(key, "review")
    prefer = (p.agents.last_run(key, "reviewer") or {}).get("profile") if round_ == 2 else None
    outcome = p.agents.agent_run(
        key, kind="rev", role="reviewer", level="high" if shown["high"] else "medium", finish=False, prefer=prefer,
        fresh=lambda h, model, effort: h.build_cmd(f"/runs/{key}/review-request.md", "reviewer", model, effort),
    ) or p.agents.collect(key)
    if outcome.kind != "ok":
        return Stop(plan_rel, outcome.kind, outcome.detail)
    written = p.runs.read(key, "review.md")
    if not (written or "").strip():
        return Stop(plan_rel, "blocked", "the reviewer wrote no review.md")
    written = plain_findings(written)
    found = [line for severity, line in new_findings(written) if severity != "nit"]
    if unreadable(written):
        detail = (f"a finding could not be read: runs/{key}/review.md; to keep this review, write its findings as "
                  "'plan.md:L<a>: <bug|risk|q>: <text>' to a file and run "
                  f"'omi_board.py doc review-add {plan_rel} --version {version} --round {round_} --from <file>'")
        return Stop(plan_rel, "blocked", detail)
    # Only the lines counted here: the board would also record an earlier finding restated as fixed.
    p.board.call("doc", "review-add", plan_rel, "--version", version, "--round", str(round_), "--from", "-",
                 stdin="\n".join(found or ["No findings."]) + "\n")
    if not found:
        return Stop(plan_rel, "clean", "")
    return _findings_stop(plan_rel, p.board.call("doc", "review-show", plan_rel)["findings"])


def _write_files(p: Ports, sq: Squad, plan_rel: str, repo: str, key: str, shown: dict, round_: int) -> None:
    """The run folder: the plan's shown version, what goes with it, and the request; an older run's copies go."""
    constraints = p.runs.read_workspace(sq.constraints) if sq.constraints else None
    if sq.constraints and constraints is None:
        raise SquadError(f"{sq.constraints}: no such constraints file")
    spec = p.runs.read_workspace(shown["spec"]) if shown["spec"] else None
    plan = p.board.call("doc", "show", plan_rel, "--version", str(shown["version"]))["content"]
    p.runs.write(key, "plan.md", plan)
    for name, text in (("spec.md", spec), ("constraints.md", constraints)):
        if text is None:
            p.runs.remove(key, name)
        else:
            p.runs.write(key, name, text)
    if p.runs.exists(key, "design"):
        p.runs.remove_tree(p.runs.path(key, "design"))
    for rel in shown["designs"]:
        p.runs.copy_design(key, rel)
    p.runs.write(key, "review-request.md", request(
        plan_rel, repo, key, round=round_, has_spec=spec is not None, designs=shown["designs"],
        has_constraints=constraints is not None, changed=shown["changed"],
        findings=shown["findings"]))
