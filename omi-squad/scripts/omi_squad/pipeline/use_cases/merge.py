"""The merge queue: rebase, re-gate and fast-forward each queued task onto develop, under the merge lock.

Whichever process pops an item from the merge queue merges it and leaves the result in the item's state.json
(`merge_result`) for the process that owns the item.
"""
import time

from . import run as run_use
from . import run_task as run_task_use
from .gate import stop_gate, gate
from ..domain.findings import KEEP
from ..domain.rebase_conflict import conflict_text
from ..domain.stops import Stop
from ..ports import Ports
from ...shared.domain.errors import InfraError, SquadError
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad

POLL_SECONDS = 10


def _set_result(p: Ports, key: str, kind: str, detail: str, before_sha: str | None = None,
                sync: Stop | None = None) -> None:
    state = p.state.load(key)
    state["merge_result"] = {"kind": kind, "detail": detail,
                             **({"before_sha": before_sha} if before_sha else {}),
                             **({"sync": {"key": sync.key, "kind": sync.kind, "detail": sync.detail}}
                                if sync else {})}
    p.state.save(key, state)


def _cleanup(p: Ports, sq: Squad, key: str, note: str = "after the merge") -> None:
    """After a merge, or for a task closed by hand at `done`: sessions' transcripts, the task's containers
    and work volume, the run's temporary files. A cleanup failure is logged in summary.md, never raised:
    the merge (or the finished run that called `finish`) must not turn into a stop for it."""
    try:
        state = p.state.load(key)
        for role, home in (("engineer", "eng"), ("reviewer", "rev")):
            if state[f"{role}_session"]:   # the session's harness keeps its transcript
                h = p.harnesses.adapter(state[f"{role}_session_harness"])
                p.containers.on_home(home, ["sh", "-c", f"rm -f {h.transcript_glob(state[f'{role}_session'])}"], h.NAME)
        p.containers.remove_group(key)
        for name in p.runs.names(key, "*"):
            if name not in KEEP:
                p.files.remove(p.runs.path(key, name))
    except (InfraError, OSError) as exc:
        p.runs.append(key, "summary.md", f"\n## Cleanup\n\nfailed {note} (clean removes what is left): {exc}\n")


def merge_one(p: Ports, sq: Squad, key: str) -> Stop | None:
    """Rebase on develop, re-gate unless nothing changed, fast-forward develop. Result also goes to state.json.
    A conflict or failed re-gate returns Stop `conflict`/`gate_fail`; a pipeline waiting on the item sends it
    back to the engineer instead (`_merge` reads state.json)."""
    p.board.move_stage(key, "merging")
    item = p.board.show(key)
    repo = item["repo"] or ""
    state = p.state.load(key)
    slot = p.agents.claim("gate", key)
    try:
        name = p.containers.ensure(key, "gate", home=None, work=False)
        p.jobs.prepare_slot(name, repo, key)
        rebased = p.jobs.job(name, "gate_job", "rebase", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                             "--base", sq.base_branch)
        if not rebased["ok"]:
            log = p.containers.exec_(name, ["git", "log", "--oneline", f"{state['base_sha']}..origin/{sq.base_branch}"],
                                     workdir=f"/ws/{repo}", check=False).stdout.strip()
            text = conflict_text(key, sq.base_branch, rebased["conflicts"], log)
            p.board.queue("done", key)
            _set_result(p, key, "conflict", text)
            return Stop(key, "conflict", text)
    finally:
        stop_gate(p, sq, key)
        p.agents.release(slot)
    if not (rebased["noop"] and state["gated_sha"] == rebased["head_sha"]):
        ok, text, _, _ = gate(p, sq, key)
        p.board.move_stage(key, "merging")
        if not ok:
            p.board.queue("done", key)
            _set_result(p, key, "gate_fail", text)
            return Stop(key, "gate_fail", text)
    # Develop before this ff: the whole rebased task is `<before>..<develop_sha>` (quality diffs the
    # range, not just the tip commit). Read it on the host hub after the re-gate, just before the ff
    # moves develop, so a commit that landed during the re-gate is not counted as this task's.
    before_sha = p.git.run(hub_path(sq, repo), "rev-parse", f"refs/heads/{sq.base_branch}", check=False)
    before_sha = before_sha if len(before_sha) == 40 else None
    slot = p.agents.claim("gate", key)
    try:
        name = p.containers.ensure(key, "gate", home=None, work=False)
        done = p.jobs.job(name, "gate_job", "ff", "--repo", f"/ws/{repo}", "--branch", f"task/{key}",
                          "--base", sq.base_branch)
        if not done["ok"]:
            p.board.queue("requeue", key)   # develop moved since the rebase: try again from the end of the queue
            return None
        p.board.queue("done", key)
        p.board.unlock(key)
        p.board.finding("resolve", "--item", key)
        p.board.move_stage(key, "done")
    finally:
        stop_gate(p, sq, key)
        p.agents.release(slot)
    _cleanup(p, sq, key)   # the merge has landed: a cleanup failure is logged there, never a stop
    # The host follows every merge at once, not only at idle: overlapping runs would otherwise leave it behind
    # the hub for as long as they overlap. A refused sync (uncommitted changes, not a fast-forward) is a `sync`
    # stop for main, carried in state.json with the merge that could not sync; the merge itself already landed.
    stop = Stop(key, "merged", done["develop_sha"])
    try:
        p.plan.sync(repo)
    except SquadError as exc:
        stop.sync = Stop(repo, "sync", str(exc))
    _set_result(p, key, "merged", done["develop_sha"], before_sha, sync=stop.sync)
    return stop


def drain_queue(p: Ports, sq: Squad, all_merged: bool = False) -> list[Stop]:
    """Merge every queued key. No pipeline waits on a key main queued from `waiting`: whoever drains it, its
    non-merged stop (conflict or failed re-gate included, under its own kind, so the next `fix` counts as an
    attempt) parks it again. Every other key belongs to a `run` that reads its result from state.json.
    Returns the stops of hand-queued keys and of the dead-drainer rows requeued below; with `all_merged`
    (the `merge` recovery, whose caller has no pipeline behind it) also every `merged` stop, so `merge`
    reports every key it merges, including one a killed run left queued.

    Holds `.omi/squad/merge.lock` (an OS lock the OS frees when this process dies) for the whole drain, so
    two live drainers never merge at once: the second returns `[]`, as when `queue next` returns None. With
    the lock held, a row still at `merging` belongs to a dead drainer: requeue it (and log it) first.
    A requeued key's failed merge parks only when no run owns it any more: `_merge` holds
    `owner-<key>.lock` while it waits, so a drainer that can take that lock itself (then releases it)
    knows the owner is gone; a live owner handles its own conflict through state.json.
    At its start and at its end the drain also parks every key an owner left unread (`_park_ownerless`).
    shortcut: one merge lock per workspace, enough while one host runs the squad."""
    handle, held = p.merge_lock.lock()
    if not held:
        return []
    try:
        stops = _park_ownerless(p, sq)
        merging = [r for r in p.board.queue("list") if r["state"] == "merging"]
        requeued = {r["key"] for r in merging}
        for row in merging:
            key = row["key"]
            # A drainer killed inside merge_one also left its gate container behind: stop it first.
            stop_gate(p, sq, key)
            p.board.queue("requeue", key)
            p.runs.append(key, "summary.md", "\nrequeued after an interrupted merge\n")
        while (popped := p.board.queue("next")) is not None:
            key = popped["key"]
            state = p.state.load(key)
            # remembered in state.json: after a lost fast-forward race the requeued key comes back at `merging`
            hand_queued = state.get("hand_queued") or p.board.show(key)["stage"] == "waiting"
            if hand_queued and not state.get("hand_queued"):
                state["hand_queued"] = True
                p.state.save(key, state)
            # Probed before merge_one (which writes merge_result): a live owner is still inside `_merge`
            # holding `owner-<key>.lock` at this point; after the write it may release the lock and start
            # its fix round before this drainer looks, which would park a key the owner is handling.
            parks = hand_queued
            signs = hand_queued
            if not parks:
                owner, taken = p.merge_lock.lock(f"owner-{key}")
                if taken:
                    p.merge_lock.unlock(owner)
                    signs = True
                    if key in requeued:
                        parks = True
            # A key no live run owns (`parks`, or a free owner lock) merges under its `live-<key>` lock,
            # so its start signs it and its unlock (after the merge and its stop are handled, in the
            # finally) clears it: its old sign never reads stopped while it merges. A live owner's key
            # merges unsigned, as before: its owner signs it. When the lock is taken the merge goes on.
            live = p.merge_lock.lock_live(f"live-{key}") if signs else None
            try:
                try:
                    stop = merge_one(p, sq, key)
                except (InfraError, SquadError) as exc:
                    p.board.queue("done", key)   # never leave the queue blocked behind a broken item
                    _set_result(p, key, "infra", str(exc))
                    stop = Stop(key, "infra", str(exc))
                if stop and stop.kind != "merged" and parks:
                    stop = run_task_use._stop(p, sq, key, stop)
                elif stop and hand_queued:
                    _clear_hand_queued(p, key)
                # Reported: hand-queued and parked stops, a requeued key's merged stop (its recovery reports
                # it), and every merged stop under `all_merged`. A live owner's failed requeued merge is not
                # reported: the owner reads it from state.json and handles it.
                if stop and (parks or (key in requeued and stop.kind == "merged")
                             or (all_merged and stop.kind == "merged")):
                    stops.append(stop)
            finally:
                p.merge_lock.unlock(live)   # the merge and its stop handled: free the sign and the lock
        return stops + _park_ownerless(p, sq)
    finally:
        p.merge_lock.unlock(handle)


def _park_ownerless(p: Ports, sq: Squad) -> list[Stop]:
    """Park (and return the stops of) keys whose owner run died before reading a failed merge: stage
    `merging`, no queue row at `queued` or `merging`, a `merge_result` that is not `merged` and not `read`,
    and an `owner-<key>.lock` this drainer can take itself. Called with the merge lock held. The read is
    checked with the owner lock held: a live owner marks its result read before it releases that lock."""
    active = {r["key"] for r in p.board.queue("list") if r["state"] in ("queued", "merging")}
    stops = []
    for item in p.board.call("list"):
        key = item["key"]
        if item.get("stage") != "merging" or key in active:
            continue
        owner, taken = p.merge_lock.lock(f"owner-{key}")
        if not taken:
            continue   # a live owner reads its own result
        try:
            result = p.state.load(key).get("merge_result")
            if result and result["kind"] != "merged" and not result.get("read"):
                stops.append(run_task_use._stop(p, sq, key, Stop(key, result["kind"], result["detail"])))
        finally:
            p.merge_lock.unlock(owner)
    return stops


def _clear_hand_queued(p: Ports, key: str) -> None:
    state = p.state.load(key)
    if state.pop("hand_queued", None) is not None:
        p.state.save(key, state)


def _merge(p: Ports, sq: Squad, key: str) -> dict:
    """Queue the item, help drain the queue, and wait until the item's merge result appears."""
    state = p.state.load(key)
    state.pop("merge_result", None)
    state.pop("hand_queued", None)   # a stale flag from a killed `merge`: this run owns the key
    p.state.save(key, state)
    # Held until this returns: a later drainer that requeues this key parks its failure only when it can
    # take this lock itself, i.e. this owner is gone (the OS frees the lock when the owner dies).
    # Another live `_merge` of the same key would be a bug upstream; its untaken lock makes its own
    # later failure look ownerless, which parks like a dead owner's.
    handle, _ = p.merge_lock.lock(f"owner-{key}")
    try:
        p.board.queue("add", key)
        while True:
            drain_queue(p, sq)
            state = p.state.load(key)
            result = state.get("merge_result")
            if result:
                # Read before the owner lock goes: a drainer that can take it then leaves this result alone.
                result["read"] = True
                p.state.save(key, state)
                return result
            time.sleep(POLL_SECONDS)
    finally:
        p.merge_lock.unlock(handle)


def merge_queued(p: Ports, sq: Squad) -> list[Stop]:
    """The `merge` recovery: image ready, then `finish` drains the queue with `all_merged` (reporting every
    key it merges) and stops the containers if idle."""
    p.images.ensure_image()
    return run_use.finish(p, sq, [], all_merged=True)
