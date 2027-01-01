"""A run: one task pipeline per key in parallel, then the idle step (drain the merge queue, clean up, sync, stop)."""

from . import merge
from . import run_task as run_task_use
from .review_plan import review_plan
from .suite_after_merge import has_related, suite_after_merge, suite_key
from ..domain.groups import refusal
from ..domain.stops import ACTIVE, Stop, waits_for_main
from ..ports import Ports
from ...shared.domain.errors import ConfigError, InfraError, SquadError
from ...shared.domain.kinds import TASK_KINDS
from ...shared.domain.squad import Squad


def _free(p: Ports, key: str, stop: Stop) -> Stop:
    """Release the locks and put the item back to ready/todo, so a later `run` picks it up again."""
    p.board.unlock(key)
    p.board.move_stage(key, "ready")
    p.board.move_status(key, "todo")
    return stop


def _free_unstarted(p: Ports, sq: Squad, key: str, stop: Stop) -> Stop:
    """A refused/infra stop before any engineer run started (no run file, no `running.json` a killed command left
    for a rescue): release locks, back to ready/todo."""
    if not p.runs.names(key, "run-*.json") and not p.runs.exists(key, "running.json"):
        _free(p, key, stop)
    return stop


def _infra_detail(exc: Exception) -> str:
    return str(exc) if isinstance(exc, InfraError) else f"{type(exc).__name__}: {exc}"


def group_refusal(board, key: str) -> str | None:
    """The refusal text for a group or a sub-task of a half done group, if any."""
    item = board.show(key)
    parent = board.show(item["parent"]) if item.get("parent") else None
    return refusal(item, parent)


def _safe(p: Ports, sq: Squad, key: str, opts: dict) -> Stop:
    """One task's pipeline under the `live-<key>` lock, so `status` can tell a running stage from an orphaned one.
    Refused, changing nothing, while another command holds it or a group check refuses the item."""
    try:
        text = group_refusal(p.board, key)
    except SquadError:
        pass   # the pipeline meets the missing/deleted key again and stops as today
    except Exception as exc:
        return Stop(key, "infra", _infra_detail(exc))
    else:
        if text:
            return Stop(key, "refused", text)
    handle = p.merge_lock.lock_live(f"live-{key}")
    if handle is None:
        return Stop(key, "refused", "another command is running this item")
    try:
        return _guarded(p, sq, key, opts)
    finally:
        p.merge_lock.unlock(handle)


def _guarded(p: Ports, sq: Squad, key: str, opts: dict) -> Stop:
    # A retry round that errors out (InfraError from resume) never reaches `done()`: its reset was recorded in
    # state at reset time, and this finally writes the summary line from that record when `done()` did not.
    # The count compare says "this run reset" without a second source; the absence check is the same guard
    # `_log_nudge`'s count gives: a line `done()` wrote is already in the file.
    retries_before = len(p.state.load(key).get("retries") or [])
    try:
        stop = run_task_use.run_task(p, sq, key, **opts)
    except SquadError as exc:
        stop = Stop(key, "refused", str(exc))
        try:
            return _free_unstarted(p, sq, key, stop)
        except SquadError:
            return stop
    except Exception as exc:   # InfraError or a dead worker: a stop, never a missing key in `stops`
        stop = Stop(key, "infra", _infra_detail(exc))
        try:
            if p.runs.names(key, "run-*.json"):   # started work waits for main, like an infra Stop
                return run_task_use._stop(p, sq, key, stop)
            return _free_unstarted(p, sq, key, stop)
        except Exception:   # the board/state itself is down: report the stop, unfreed and unparked
            return stop
    finally:
        retries = p.state.load(key).get("retries") or []
        if len(retries) > retries_before:
            line = f"retry: attempts reset by main (was {retries[-1]})"
            if line not in (p.runs.read(key, "summary.md") or ""):
                run_task_use._log_retry(p, key, retries[-1])
    if stop.kind in ("infra", "refused"):
        return _free_unstarted(p, sq, key, stop)
    if stop.kind == "quota":   # every subscription resting: back to ready even mid-pipeline, `run` again later
        return _free(p, key, stop)
    return stop


def run(p: Ports, sq: Squad, keys: list[str], on_stop=None, **opts) -> list[Stop]:
    """One pipeline per key in parallel; returns when every one has stopped. Then sync and stop if idle.
    `on_stop(stop)` is called from the task's thread the moment it stops, one call at a time."""
    p.images.ensure_image()
    stops: dict[str, Stop] = {}

    def done(key: str, stop: Stop) -> None:
        stops[key] = stop
        if on_stop:
            on_stop(stop)

    p.parallel.each(lambda key: _safe(p, sq, key, opts), keys, done)
    return finish(p, sq, [stops.get(k) or Stop(k, "infra", "worker thread died") for k in keys])


def run_plan_review(p: Ports, sq: Squad, plan_rel: str) -> list[Stop]:
    p.images.ensure_image()
    try:
        stop = review_plan(p, sq, plan_rel)
    except InfraError as exc:
        stop = Stop(plan_rel, "infra", str(exc))
    return finish(p, sq, [stop] if stop else [])


def finish(p: Ports, sq: Squad, result: list[Stop], all_merged: bool = False) -> list[Stop]:
    """A run drains the merge queue before it ends: an item main queued from `waiting` while the run was
    live merges here, its stop joining the result. Then, when nothing runs any more: clean up a task closed
    by hand at `done` or `cancelled` (its group still in Docker), sync every host repo, then stop every
    container (a waiting task's group and volumes stay, so it resumes in them; a merged one already removed
    its own), then run each `related` repo's suite, after `stop_all`, so a command never stops containers
    after a suite."""
    # drain_queue decides which stops are this run's to report: hand-queued keys (decided per key when it
    # pops one, so a key queued while the drain runs is included) and dead-drainer rows it requeues; the
    # `merge` recovery passes all_merged so it reports every key it merges.
    result.extend(merge.drain_queue(p, sq, all_merged=all_merged))
    for stop in list(result):   # a per-merge `sync` stop riding on a merged stop, unpacked beside it
        if stop.sync:
            result.insert(result.index(stop) + 1, stop.sync)
            stop.sync = None
    items = p.board.call("list")
    tasks = [i for i in items if i["kind"] in TASK_KINDS]
    waiting = [i for i in tasks if waits_for_main(i)]
    if not any(i["stage"] in ACTIVE and i not in waiting for i in tasks):
        held = p.containers.owners()
        for item in tasks:
            if (item["stage"] == "done" or item["status"] == "cancelled") and item["key"] in held:
                merge._cleanup(p, sq, item["key"], note="at finish")
        repos = p.plan.repos()
        synced = {s.key for s in result if s.kind == "sync"}   # a repo the per-merge sync already reported
        for repo in repos:
            if repo in synced:
                continue
            try:
                p.plan.sync(repo)
            except SquadError as exc:
                result.append(Stop(repo, "sync", str(exc)))
        # A plan-level item's group still running is a review-plan in progress (it removes its group when done).
        # Another command's suite may be running in its repo's suite group.
        p.containers.stop_all(keep={i["key"] for i in items if i["kind"] not in TASK_KINDS}
                              | {"release"} | {suite_key(repo) for repo in repos})
        for repo in repos:
            try:
                if not has_related(p, sq, repo):
                    continue
                stop = suite_after_merge(p, sq, repo)
            except (SquadError, ConfigError) as exc:
                result.append(Stop(repo, "infra", str(exc)))
                continue
            if stop:
                result.append(stop)
    return result
