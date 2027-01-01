"""Task commands: run, fix, split, gate, merge, collect. Each handler gets (args, root) and returns (json data, text)
and may add its own exit code (stop points)."""
import shutil
from pathlib import Path

from .. import wiring
from ...agents.domain.report import Outcome
from ...agents.use_cases.collect import collect as agents_collect
from ...pipeline.domain.stops import Stop, needs_main, stage_before_wait
from ...pipeline.use_cases import run as run_use
from ...pipeline.use_cases.gate import gate
from ...pipeline.use_cases.merge import merge_queued
from ...pipeline.use_cases.run_task import RESCUE_STAGES
from ...pipeline.use_cases.split import split
from ...plan.use_cases.next_tasks import next_tasks as plan_next_tasks
from ...shared.adapters import settings_file
from ...shared.adapters.board_client import BoardClient
from ...shared.adapters.docker import images as docker_images
from ...shared.adapters.run_state import RunState
from ...shared.domain.errors import InfraError, SquadError
from ...shared.domain.paths import runs_dir
from .output import EXIT_NEEDS_MAIN, _outcome_out, _run_out, _stops_out


def _cmd_collect(args, root):
    board = BoardClient(root)
    sq = settings_file.load(root)
    outcome = agents_collect(wiring.agents_ports(sq, board), args.key)
    if outcome.kind == "no_report":
        # Outside the pipeline a missing report is the blocked stop it was before no_report existed: move the
        # item and print blocked, so finish/waits_for_main park it instead of treating it as still active.
        board.move_status(args.key, "blocked")
        outcome = Outcome("blocked", outcome.detail)
    elif outcome.kind == "cut_off":
        # Outside the pipeline nothing resumes a cut-off run: print it as the infra stop it was.
        outcome = Outcome("infra", outcome.detail)
    return _outcome_out(args.key, outcome.kind, outcome.detail)


def _cmd_run(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    if args.plan and not args.wave:
        raise SquadError("--plan needs --wave")
    if args.wave:
        keys = [t["key"] for t in plan_next_tasks(wiring.plan_ports(sq, board), sq, args.plan)][:sq.max_parallel]
    elif args.keys:
        keys = args.keys
    else:
        raise SquadError("run needs item keys or --wave")
    if args.profile and args.profile not in sq.profiles:
        raise SquadError(f"unknown profile '{args.profile}'; known: {', '.join(sq.profiles)}")
    if not keys:
        return [], "(nothing ready)", 0
    return _run_out(args, run_use.run, wiring.pipeline_ports(sq, board), sq, keys, profile=args.profile, model=args.model, effort=args.effort)


def _cmd_fix(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    if args.profile and args.profile not in sq.profiles:
        raise SquadError(f"unknown profile '{args.profile}'; known: {', '.join(sq.profiles)}")
    source = Path(args.file)
    source = source if source.is_absolute() or source.exists() else root / source
    if not source.is_file():
        raise SquadError(f"{args.file}: no such file")
    text = run_use.group_refusal(board, args.key)
    if text:
        return _refused(args.key, text)
    p = wiring.pipeline_ports(sq, board)
    docker_images.ensure_image(sq)   # a build here, not between this lock and the one `run` takes
    handle = p.merge_lock.lock_live(f"live-{args.key}")
    if handle is None:   # before the copy: a refused `fix` leaves no message for a later review to read
        return _refused(args.key)
    try:
        folder = runs_dir(sq, args.key)
        folder.mkdir(parents=True, exist_ok=True)
        if source.resolve().parent != folder.resolve():
            n = 1
            while (folder / f"fix-{n}.md").exists():
                n += 1
            target = folder / f"fix-{n}.md"
            shutil.copy2(source, target)
            source = target
    finally:
        p.merge_lock.unlock(handle)   # `run` takes it again
    return _run_out(args, run_use.run, p, sq, [args.key], start="fix", retry=args.retry, profile=args.profile,
                    message_file=f"/runs/{args.key}/{source.name}")


def _cmd_split(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    docker_images.ensure_image(sq)
    done = split(wiring.pipeline_ports(sq, board), sq, args.key)
    return done, (f"{done['key']} split: {done['to']} goes on with its branch, commits and session; "
                  f"next: omi_squad.py fix {done['to']} {done['file']}")


def _refused(key, text="another command is running this item"):
    """What `run` prints for an item another live command holds, or that a group check refuses."""
    return _stops_out([Stop(key, "refused", text)])


def _cmd_gate(args, root):
    """Recovery: an item a killed command left at `running` or `fixing` is rescued and goes on like `run`.
    Else gate the branch; when it passes and the item was stuck at the gate or review, or parked at needs_decision/blocked/scope, go on like `run`.
    Parked for `infra` (not `blocked`): from `fixing` it is recovered first (the slot's unpushed work pushed,
    before any gate), from `merging` a passing gate goes on to the review, from `running` the gate only
    reports (half-done work is resumed with `run`, never sent to review); a `blocked` item never goes on.
    Refused, changing nothing, while another command holds the item's live lock."""
    sq, board = settings_file.load(root), BoardClient(root)
    text = run_use.group_refusal(board, args.key)
    if text:
        return _refused(args.key, text)
    if any(r["key"] == args.key for r in board.queue("list")):
        raise SquadError(f"{args.key} is in the merge queue: run merge")
    p = wiring.pipeline_ports(sq, board)
    handle = p.merge_lock.lock_live(f"live-{args.key}")
    if handle is None:
        return _refused(args.key)
    try:
        go_on, result = _gate_locked(p, sq, board, args.key)
    finally:
        p.merge_lock.unlock(handle)   # `run` takes it again
    if go_on:
        return _run_out(args, run_use.run, p, sq, [args.key], **go_on)
    ok, text, _outside, _stop = result
    synced = run_use.finish(p, sq, [])   # like run/merge: drain, sync and stop the containers when idle
    lines = [f"{s.key} {s.kind}: {s.detail}" for s in synced]
    code = 3 if any(s.kind == "infra" for s in synced) else \
        0 if ok and not any(map(needs_main, synced)) else EXIT_NEEDS_MAIN
    return ({"key": args.key, "ok": ok, "detail": text,
             "stops": [{"key": s.key, "kind": s.kind, "detail": s.detail} for s in synced]},
            "\n".join([f"{args.key} gate {'ok' if ok else 'FAIL'}\n{text}".strip(), *lines]),
            code)


def _gate_locked(p, sq, board, key):
    """`gate`'s work under the item's live lock: (options of the `run` it goes on through, or None; the gate's result
    when it does not go on)."""
    item = board.show(key)
    if item["stage"] in RESCUE_STAGES:
        return {"start": "recover"}, None
    # Before gate() moves the stage. An item parked at review findings waits for main and is not stuck;
    # an item at stage `review` whose re-review died is stuck too, whatever `last_stop` still says.
    state = RunState(sq).load(key)
    stage = stage_before_wait(item, state)
    last_stop = state.get("last_stop")
    if item["stage"] == "waiting" and stage == "fixing" and last_stop == "infra" \
            and item["status"] != "blocked":
        # Parked for infra from fixing: its slot may hold work the hub never got (the push that failed);
        # recover pushes it first, before any gate would read/reset the hub branch.
        return {"start": "recover"}, None
    stuck = item["status"] != "blocked" and (
        stage == "gate" or (stage == "review" and not (item["stage"] == "waiting" and last_stop == "findings")))
    docker_images.ensure_image(sq)

    def restore():   # put back the stage and status gate() changed (a blocked item stays blocked)
        if item["stage"]:
            board.move_stage(key, item["stage"])
        if board.show(key)["status"] != item["status"]:
            board.move_status(key, item["status"])

    try:
        result = gate(p, sq, key)
    except InfraError:
        restore()
        raise
    ok, _text, outside, gate_stop = result
    if ok and item["status"] in ("blocked", "in_progress", "in_review") and \
            (stuck or last_stop in ("needs_decision", "blocked", "scope") or
             (last_stop == "infra" and stage == "merging" and item["status"] != "blocked")):
        board.move_status(key, "in_progress")
        return {"start": "review"}, None
    if not ok and item["status"] in ("in_progress", "in_review") and not outside \
            and (gate_stop is None or gate_stop.kind != "uncollected"):
        # A failed manual gate on started work is the engineer's to fix, like a gate fail in `run`:
        # continue from its gate-fail fix loop (gate log, attempt counts), without re-running this
        # gate. A scope failure still stops for main (Files decision); a `todo`, `done`, `cancelled`
        # or `blocked` item's FAIL is printed by `_cmd_gate`.
        return {"start": "gate", "gate_result": result}, None
    restore()
    return None, result


def _cmd_merge(args, root):
    sq = settings_file.load(root)
    return _stops_out(merge_queued(wiring.pipeline_ports(sq, BoardClient(root)), sq))
