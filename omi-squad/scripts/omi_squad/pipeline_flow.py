"""The run/fix pipeline: dispatch -> gate -> review (medium or high risk) -> merge queue, with fix rounds, until a stop point.

A pipeline ends only at a stop of spec 6.9. Gate failures and rebase conflicts go back to the engineer without
waking main, until max_attempts. The merge queue itself is `pipeline/use_cases/merge.py`.
"""
import re
import threading

from .plan.use_cases.sync import sync as plan_sync
from .agents.domain.report import Outcome, parse_report
from .agents.use_cases import dispatch as dispatch_use
from .agents.use_cases.dispatch import resume as agents_resume
from .entry import wiring
from .pipeline.domain.findings import _numbered
from .pipeline.domain.stops import ACTIVE, WAIT_FOR_MAIN, Stop, waits_for_main
from .pipeline.use_cases import merge as merge_use
from .pipeline.use_cases.gate import gate
from .pipeline.use_cases.review import _write, review
from .pipeline.use_cases.review_plan import review_plan
from .shared.adapters.docker import images as docker_images
from .shared.adapters.docker.containers import DockerContainers
from .shared.adapters.board_client import BoardClient
from .shared.domain.errors import InfraError, SquadError
from .shared.domain.squad import Squad
from .shared.adapters.run_state import RunState
from .shared.domain.kinds import TASK_KINDS
from .shared.domain.paths import runs_dir

# ---- fix rounds and the pipeline ----------------------------------------------------------------------------

def _outcome_stop(key: str, outcome: Outcome) -> Stop | None:
    return None if outcome.kind == "ok" else Stop(key, outcome.kind, outcome.detail)


def _nudge_no_report(sq: Squad, board: BoardClient, key: str, stop: Stop | None) -> Stop | None:
    """One free resume asking the engineer to write its missing report. A second miss in the same round is
    the blocked stop for main (`engineer wrote no valid report.md`), as before the nudge existed."""
    if stop is None or stop.kind != "no_report":
        return stop
    folder = runs_dir(sq, key)
    folder.mkdir(parents=True, exist_ok=True)
    message = _write(sq, key, "report-nudge.md",
                     f"Your run ended without /runs/{key}/report.md. Do not change code unless the task is "
                     f"unfinished; write the report in the format task.md gives, then finish.\n")
    # summary.md is rewritten wholesale by the next valid report's collect: count the nudge in state now,
    # and `pipeline` appends the "report nudge" line next to the retry line once the round is over.
    state = RunState(sq).load(key)
    state["report_nudges"] = state.get("report_nudges", 0) + 1
    RunState(sq).save(key, state)
    second = fix_round(sq, board, key, message, count=False)
    if second is None:
        return None
    if second.kind == "no_report":
        board.move_status(key, "blocked")
        return Stop(key, "blocked", "engineer wrote no valid report.md")
    return second


def _max_attempts(key: str, attempts: int, limit: int) -> Stop:
    return Stop(key, "max_attempts",
                f"attempts {attempts}/{limit}: retry with 'omi_squad.py fix {key} <file> --retry'")


def fix_round(sq: Squad, board: BoardClient, key: str, message_file: str, count: bool = True) -> Stop | None:
    state = RunState(sq).load(key)
    if count and state["attempts"] >= sq.max_attempts:
        # A refused round is not an attempt: no count, no resume (main retries explicitly with --retry).
        board.move_status(key, "blocked")
        board.finding("release", "--item", key)
        return _max_attempts(key, state["attempts"], sq.max_attempts)
    if count:
        state["attempts"] += 1
        RunState(sq).save(key, state)
    try:
        board.move_stage(key, "fixing")
        stop = _outcome_stop(key, agents_resume(wiring.agents_ports(sq, board), sq, key, message_file))
    except InfraError:
        if count:   # an infra failure raised before any outcome is no more an attempt than an infra stop
            state = RunState(sq).load(key)
            state["attempts"] -= 1
            RunState(sq).save(key, state)
        raise
    if count and stop and stop.kind in ("quota", "infra"):   # a usage limit / infra failure is never an attempt
        state = RunState(sq).load(key)
        state["attempts"] -= 1
        RunState(sq).save(key, state)
    return stop


def _stop(sq: Squad, board: BoardClient, key: str, stop: Stop) -> Stop:
    """Record the stop; one where main must act parks the item at stage `waiting`, remembering where it was."""
    state = RunState(sq).load(key)
    state["last_stop"] = stop.kind
    state.pop("hand_queued", None)   # parked again: a later hand `queue add` sets it anew
    started = any(runs_dir(sq, key).glob("run-*.json"))
    # an infra stop before any run is freed back to ready by `_safe`: no park, no stale stage_before_wait
    parks = stop.kind in WAIT_FOR_MAIN and (started or stop.kind != "infra")
    stage = board.show(key)["stage"] if parks else None
    if stage and stage != "waiting":   # a stop of a still-waiting item (max_attempts in `fix`) keeps the first
        state["stage_before_wait"] = stage
    RunState(sq).save(key, state)
    if stage and stage != "waiting":
        board.move_stage(key, "waiting")
    return stop


def _scope_stop(sq: Squad, key: str, outside: list[str]) -> Stop:
    """The change is outside Files: stop for main (not an attempt), naming the paths and the engineer's reason
    from its report's Ruling lines that name one of them whole (`none` when it gave none)."""
    try:
        report_text = (runs_dir(sq, key) / "report.md").read_text(encoding="utf-8")
    except OSError:
        report_text = ""
    report = parse_report(report_text)
    reasons = [r for r in report["rulings"]
               if any(re.search(rf"(?<![\w./-]){re.escape(p)}(?![\w/-])", r) for p in outside)]
    reason = "; ".join(reasons) if reasons else "none"
    return Stop(key, "scope", f"{', '.join(outside)}; engineer's reason: {reason}")


def pipeline(sq: Squad, board: BoardClient, key: str, start: str = "dispatch", profile: str | None = None,
             model: str | None = None, effort: str | None = None, message_file: str | None = None,
             retry: bool = False) -> Stop:
    reset = None
    nudges_before = RunState(sq).load(key).get("report_nudges", 0)
    if start == "fix" and retry:
        # Main's explicit decision at the attempt limit: the counter restarts, the session, the branch
        # and the file locks stay. Outside the limit `--retry` resets nothing, whatever the last stop was.
        state = RunState(sq).load(key)
        if state["attempts"] >= sq.max_attempts:
            reset = state["attempts"]
            # Recorded in state (survives summary.md rewrites) at reset time, so even a round that errors out
            # (InfraError from resume) leaves its trace; the summary line lands once at the end (see _log_retry).
            state["retries"] = [*state.get("retries", []), reset]
            state["attempts"] = 0
            RunState(sq).save(key, state)
            board.move_status(key, "in_progress")
    if start == "review":
        stop = None   # the gate already passed (manual `gate`): no dispatch, no second gate
    elif start == "fix":
        # Answering a question is not a failed round; fixing findings is.
        counted = RunState(sq).load(key).get("last_stop") not in ("needs_decision", "blocked")
        stop = _nudge_no_report(sq, board, key, fix_round(sq, board, key, message_file, count=counted))
    elif start == "dispatch" and RunState(sq).load(key).get("last_stop") == "max_attempts" \
            and RunState(sq).load(key)["attempts"] >= sq.max_attempts:
        attempts = RunState(sq).load(key)["attempts"]
        stop = _max_attempts(key, attempts, sq.max_attempts)
    else:
        stop = _nudge_no_report(sq, board, key,
                                 _outcome_stop(key, dispatch_use.dispatch(wiring.agents_ports(sq, board), sq, key, profile, model, effort)))

    def done(stop: Stop) -> Stop:
        _log_retry(sq, key, reset)
        _log_nudge(sq, key, nudges_before)
        return _stop(sq, board, key, stop)

    if stop:
        return done(stop)
    gated = start == "review"
    while True:
        ok, text, outside = (True, "", []) if gated else gate(wiring.pipeline_ports(sq, board), sq, key)
        gated = False
        if not ok:
            if outside:   # outside Files: main decides (extend Files, or undo) — never a counted round
                return done(_scope_stop(sq, key, outside))
            message = _write(sq, key, _numbered(_names(sq, key), "gate-fail"), text)
            stop = _nudge_no_report(sq, board, key, fix_round(sq, board, key, message))
            if stop:
                return done(stop)
            continue
        stop = review(wiring.pipeline_ports(sq, board), sq, key)
        if stop:
            return done(stop)
        result = merge_use._merge(wiring.pipeline_ports(sq, board), sq, key)
        if result["kind"] in ("merged", "infra"):
            merged = Stop(key, result["kind"], result["detail"])
            if result["kind"] == "merged" and result.get("sync"):   # a refused per-merge sync for main
                merged.sync = Stop(result["sync"]["key"], result["sync"]["kind"], result["sync"]["detail"])
            return done(merged)
        stop = _nudge_no_report(sq, board, key,
                                 fix_round(sq, board, key, _write(sq, key, _numbered(_names(sq, key), "conflict"),
                                                                  result["detail"])))
        if stop:
            return done(stop)


def _names(sq: Squad, key: str) -> set[str]:
    """The file names in runs/<KEY>/ (none when it does not exist yet)."""
    folder = runs_dir(sq, key)
    return {path.name for path in folder.iterdir()} if folder.exists() else set()


def _log_retry(sq: Squad, key: str, reset: int | None) -> None:
    """Append the retry line to summary.md when this pipeline reset attempts. Called at every stop return
    (via `done`), after the last summary.md rewrite of the round, so the line survives a valid report's
    wholesale rewrite of summary.md; `_safe`'s finally writes it when the round errored out as well."""
    if reset is None:
        return
    folder = runs_dir(sq, key)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"\nretry: attempts reset by main (was {reset})\n")


def _log_nudge(sq: Squad, key: str, nudges_before: int) -> None:
    """Append `report nudge` to summary.md when this pipeline nudged. Called at every stop return, after the
    last summary.md rewrite of the round (a valid report's collect rewrites the file wholesale)."""
    if RunState(sq).load(key).get("report_nudges", 0) > nudges_before:
        folder = runs_dir(sq, key)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "summary.md").open("a", encoding="utf-8", newline="\n") as f:
            f.write("\nreport nudge\n")


def _free(board: BoardClient, key: str, stop: Stop) -> Stop:
    """Release the locks and put the item back to ready/todo, so a later `run` picks it up again."""
    board.unlock(key)
    board.move_stage(key, "ready")
    board.move_status(key, "todo")
    return stop


def _free_unstarted(sq: Squad, board: BoardClient, key: str, stop: Stop) -> Stop:
    """A refused/infra stop before any engineer run started (no run file): release locks, back to ready/todo."""
    if not any(runs_dir(sq, key).glob("run-*.json")):
        _free(board, key, stop)
    return stop


def _safe(sq: Squad, board: BoardClient, key: str, opts: dict) -> Stop:
    # A retry round that errors out (InfraError from resume) never reaches `done()`: its reset was recorded in
    # state at reset time, and this finally writes the summary line from that record when `done()` did not.
    # The count compare says "this run reset" without a second source; the absence check is the same guard
    # `_log_nudge`'s count gives: a line `done()` wrote is already in the file.
    retries_before = len(RunState(sq).load(key).get("retries") or [])
    try:
        stop = pipeline(sq, board, key, **opts)
    except InfraError as exc:
        stop = Stop(key, "infra", str(exc))
        if any(runs_dir(sq, key).glob("run-*.json")):   # started work waits for main, like an infra Stop
            try:
                return _stop(sq, board, key, stop)
            except InfraError:   # the board itself is down or busy: report the stop, unparked
                return stop
        return _free_unstarted(sq, board, key, stop)
    except SquadError as exc:
        return _free_unstarted(sq, board, key, Stop(key, "refused", str(exc)))
    finally:
        retries = RunState(sq).load(key).get("retries") or []
        if len(retries) > retries_before:
            line = f"retry: attempts reset by main (was {retries[-1]})"
            summary = runs_dir(sq, key) / "summary.md"
            text = summary.read_text(encoding="utf-8") if summary.exists() else ""
            if line not in text:
                _log_retry(sq, key, retries[-1])
    if stop.kind in ("infra", "refused"):
        return _free_unstarted(sq, board, key, stop)
    if stop.kind == "quota":   # every subscription resting: back to ready even mid-pipeline, `run` again later
        return _free(board, key, stop)
    return stop


def run(sq: Squad, board: BoardClient, keys: list[str], on_stop=None, **opts) -> list[Stop]:
    """One pipeline per key in parallel; returns when every one has stopped. Then sync and stop if idle.
    `on_stop(stop)` is called from the task's thread the moment it stops, one call at a time."""
    docker_images.ensure_image(sq)
    stops: dict[str, Stop] = {}
    lock = threading.Lock()

    def work(key):
        stop = _safe(sq, board, key, opts)
        with lock:
            stops[key] = stop
            if on_stop:
                on_stop(stop)

    threads = [threading.Thread(target=work, args=(k,)) for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return _finish(sq, board, [stops[k] for k in keys])


def run_plan_review(sq: Squad, board: BoardClient, plan_rel: str) -> list[Stop]:
    docker_images.ensure_image(sq)
    try:
        stop = review_plan(wiring.pipeline_ports(sq, board), sq, plan_rel)
    except InfraError as exc:
        stop = Stop(plan_rel, "infra", str(exc))
    return _finish(sq, board, [stop] if stop else [])


def _finish(sq: Squad, board: BoardClient, result: list[Stop], all_merged: bool = False) -> list[Stop]:
    """A run drains the merge queue before it ends: an item main queued from `waiting` while the run was
    live merges here, its stop joining the result. Then, when nothing runs any more: clean up a task closed
    by hand at `done` or `cancelled` (its group still in Docker), sync every host repo, then stop every
    container (a waiting task's group and volumes stay, so it resumes in them; a merged one already removed
    its own)."""
    # drain_queue decides which stops are this run's to report: hand-queued keys (decided per key when it
    # pops one, so a key queued while the drain runs is included) and dead-drainer rows it requeues; the
    # `merge` recovery passes all_merged so it reports every key it merges.
    result.extend(merge_use.drain_queue(wiring.pipeline_ports(sq, board), sq, all_merged=all_merged))
    for stop in list(result):   # a per-merge `sync` stop riding on a merged stop, unpacked beside it
        if stop.sync:
            result.insert(result.index(stop) + 1, stop.sync)
            stop.sync = None
    items = board.call("list")
    tasks = [i for i in items if i["kind"] in TASK_KINDS]
    waiting = [i for i in tasks if waits_for_main(i)]
    if not any(i["stage"] in ACTIVE and i not in waiting for i in tasks):
        held = DockerContainers(sq).owners()
        for item in tasks:
            if (item["stage"] == "done" or item["status"] == "cancelled") and item["key"] in held:
                merge_use._cleanup(wiring.pipeline_ports(sq, board), sq, item["key"], note="at finish")
        synced = {s.key for s in result if s.kind == "sync"}   # a repo the per-merge sync already reported
        plan_p = wiring.plan_ports(sq, board)
        for repo in plan_p.repos.repos():
            if repo in synced:
                continue
            try:
                plan_sync(plan_p, sq, repo)
            except SquadError as exc:
                result.append(Stop(repo, "sync", str(exc)))
        # A plan-level item's group still running is a review-plan in progress (it removes its group when done).
        DockerContainers(sq).stop_all(keep={i["key"] for i in items if i["kind"] not in TASK_KINDS} | {"release"})
    return result

