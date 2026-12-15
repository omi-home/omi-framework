"""omi-squad CLI: commands map to feature modules; errors become one stderr line and an exit code.

Exit codes: 0 done, 1 user error, 2 root/config error, 3 infrastructure error, 10 stopped where main must decide.
Each handler gets (args, root) and returns (json data, text).
"""
import argparse
import json
import os
import sys
from pathlib import Path

import shutil

from .agents.domain.report import Outcome
from .agents.use_cases.collect import collect as agents_collect
from .entry import wiring
from .pipeline.domain.stops import needs_main, stage_before_wait, waits_for_main
from .pipeline.use_cases.gate import gate
from .pipeline.use_cases import run as run_use
from .pipeline.use_cases.merge import merge_queued
from .plan.use_cases.init import init as plan_init
from .plan.use_cases.next_tasks import next_tasks as plan_next_tasks
from .plan.use_cases.sync import sync as plan_sync
from .quality.use_cases.accept import accept as quality_accept
from .quality.use_cases.quality_control import run as quality_run
from .release.use_cases.finish import finish as release_finish
from .release.use_cases.start import start as release_start
from .shared.adapters.run_state import RunState
from .shared.domain.kinds import TASK_KINDS
from .shared.domain.paths import runs_dir
from .shared.adapters.docker import cli as docker_cli
from .shared.adapters.docker import images as docker_images
from .shared.adapters.docker import volumes as docker_volumes
from .shared.adapters.docker.containers import DockerContainers
from .shared.adapters import settings_file
from .shared.adapters.board_client import BoardClient
from .shared.domain.errors import ConfigError, InfraError, SquadError
from .shared.domain.squad import Squad, label_of
from .workspace.domain.status_text import status_text
from .workspace.use_cases.setup import setup as workspace_setup
from .workspace.use_cases.status import status as workspace_status

EXIT_NEEDS_MAIN = 10


class _Parser(argparse.ArgumentParser):
    """Usage errors are user errors: exit 1 with one line."""

    def error(self, message):
        raise SquadError(message)


def check_root(root: Path) -> None:
    root = Path(root)
    if not root.is_dir():
        raise ConfigError(f"{root} is not a folder")
    if (root / ".git").exists():
        raise ConfigError(f"{root} is a git repository root; run it in the workspace folder that holds it")


# ---- handlers ---------------------------------------------------------------------------------------------

def _cmd_up(args, root):
    """Containers start with their step; `up` only makes sure the image is built."""
    image = docker_images.ensure_image(settings_file.load(root))
    return {"image": image}, f"image {image} ready"


def _cmd_down(args, root):
    """Stop every container of the workspace; groups and volumes stay (`clean` removes them)."""
    DockerContainers(settings_file.load(root)).stop_all()
    return {"down": True}, "containers stopped"


def _cmd_clean(args, root):
    """A task waiting for main with a stored session keeps the session volumes; --all removes them anyway and
    clears those sessions, so the task's next fix or review starts fresh instead of resuming a lost one."""
    sq, board = settings_file.load(root), BoardClient(root)
    holders = [i["key"] for i in board.call("list") if i["kind"] in TASK_KINDS and waits_for_main(i)
               and any(RunState(sq).load(i["key"])[f"{r}_session"] for r in ("engineer", "reviewer"))]
    if args.all:   # before the volumes go: a stopped clean never leaves a session id that points nowhere
        for key in holders:
            state = RunState(sq).load(key)
            state["engineer_session"] = state["reviewer_session"] = None
            RunState(sq).save(key, state)
        notes = [f"{key}: sessions cleared; its next fix or review starts fresh" for key in holders]
    else:
        notes = [f"{key}: session volumes kept (it waits for main); clean --all removes them" for key in holders]
    removed = docker_volumes.clean(sq, args.all, keep_tasks=set(holders))
    kept = workspace_status(wiring.workspace_ports(sq, board), sq)["kept"]
    text = "\n".join(removed + notes + [f"kept {k['key']}: {k['reason']}" for k in kept]) or "nothing to remove"
    return {"removed": removed, "waiting": holders, "sessions_cleared": bool(args.all and holders), "kept": kept}, text


def _cmd_setup(args, root):
    sq = Squad(root=Path(root).resolve(), base_branch="", max_parallel=0, max_attempts=0, gate_slots=0, profiles={},
               apps=[], label=label_of(str(root)))   # setup needs only the root: it must run before and without squad settings
    changed = workspace_setup(wiring.workspace_ports(sq, BoardClient(root)), sq)
    return {"changed": changed}, "\n".join(changed) or "already set up"


def _cmd_status(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    data = workspace_status(wiring.workspace_ports(sq, board), sq)
    return data, status_text(data)


def _cmd_init(args, root):
    board = BoardClient(root)
    sq = settings_file.load(root)
    data = plan_init(wiring.plan_ports(sq, board), sq, Path(args.plan).as_posix())
    return data, f"repos {', '.join(data['repos'])}; ready {', '.join(data['ready']) or '-'}"


def _cmd_next(args, root):
    sq = settings_file.load(root)
    data = plan_next_tasks(wiring.plan_ports(sq, BoardClient(root)), sq)
    return data, "\n".join(f"{t['key']}  {t['level']}  {t['title']}" for t in data) or "(nothing ready)"


def _cmd_sync(args, root):
    sq = settings_file.load(root)
    p = wiring.plan_ports(sq, BoardClient(root))
    data = {repo: plan_sync(p, sq, repo) for repo in ([args.repo] if args.repo else p.repos.repos())}
    return data, "\n".join(f"{repo} develop at {sha[:10]}" for repo, sha in data.items())


OUTCOME_EXIT = {"ok": 0, "merged": 0, "infra": 3}


def _outcome_out(key, kind, detail):
    """One stop line; exit 0 when nothing needs main, 3 for infrastructure, 10 when main must decide."""
    text = f"{key} {kind}" + (f": {detail}" if detail else "")
    return {"key": key, "kind": kind, "detail": detail}, text, OUTCOME_EXIT.get(kind, EXIT_NEEDS_MAIN)


def _cmd_collect(args, root):
    board = BoardClient(root)
    sq = settings_file.load(root)
    outcome = agents_collect(wiring.agents_ports(sq, board), sq, args.key)
    if outcome.kind == "no_report":
        # Outside the pipeline a missing report is the blocked stop it was before no_report existed: move the
        # item and print blocked, so finish/waits_for_main park it instead of treating it as still active.
        board.move_status(args.key, "blocked")
        outcome = Outcome("blocked", outcome.detail)
    return _outcome_out(args.key, outcome.kind, outcome.detail)


def _stop_line(s):
    return f"{s.key} {s.kind}" + (f": {s.detail}" if s.detail else "")


def _print_stop(stop):
    print(_stop_line(stop), flush=True)


def _stops_out(stops, streamed=()):
    """One line per stop not already streamed; exit 3 if any infrastructure stop, else 10 if main must
    decide, else 0."""
    data = [{"key": s.key, "kind": s.kind, "detail": s.detail} for s in stops]
    text = "\n".join(_stop_line(s) for s in stops if s not in streamed)
    code = 3 if any(s.kind == "infra" for s in stops) else EXIT_NEEDS_MAIN if any(map(needs_main, stops)) else 0
    return data, text if text or stops else "(nothing to run)", code


def _run_out(args, run, *a, **kw):
    """Run pipelines; without --json each stop line is printed (and flushed) the moment its task stops, and
    any stop `finish` adds afterwards (a drained hand-queued merge) is printed here."""
    streamed = not args.json
    seen = []

    def on_stop(stop):
        seen.append(stop)
        _print_stop(stop)
    stops = run(*a, on_stop=on_stop if streamed else None, **kw)
    return _stops_out(stops, streamed=seen)


def _cmd_run(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    if args.wave:
        keys = [t["key"] for t in plan_next_tasks(wiring.plan_ports(sq, board), sq)][:sq.max_parallel]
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
    source = Path(args.file)
    source = source if source.is_absolute() or source.exists() else root / source
    if not source.is_file():
        raise SquadError(f"{args.file}: no such file")
    folder = runs_dir(sq, args.key)
    folder.mkdir(parents=True, exist_ok=True)
    if source.resolve().parent != folder.resolve():
        n = 1
        while (folder / f"fix-{n}.md").exists():
            n += 1
        target = folder / f"fix-{n}.md"
        shutil.copy2(source, target)
        source = target
    return _run_out(args, run_use.run, wiring.pipeline_ports(sq, board), sq, [args.key], start="fix", retry=args.retry,
                    message_file=f"/runs/{args.key}/{source.name}")


def _cmd_quality_control(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    if args.first == "accept":
        if not args.repo:
            raise SquadError("quality-control accept needs the repo path")
        if not args.reason:
            raise SquadError("quality-control accept needs --reason TEXT")
        data = quality_accept(wiring.quality_ports(sq, board), sq, args.repo, args.criterion or None, args.reason)
        accepted = ", ".join(data["accepted"]) or "(none)"
        return data, f"quality-control {args.repo} accepted: {accepted} ({args.reason})", 0
    if args.repo or args.rest:
        raise SquadError("usage: quality-control <repo> | "
                         "quality-control accept <repo> [--criterion ID ...] --reason TEXT")
    stop = quality_run(wiring.quality_ports(sq, board), sq, args.first)
    data, _, code = _stops_out([stop])
    line = f"quality-control {args.first} {stop.kind}" + (f": {stop.detail}" if stop.detail else "")
    return data, line, code


def _cmd_review_plan(args, root):
    sq = settings_file.load(root)
    data, text, code = _stops_out(run_use.run_plan_review(wiring.pipeline_ports(sq, BoardClient(root)), sq,
                                                          Path(args.plan).as_posix()))
    return data, text if data else "no findings", code


def _units(data: dict) -> str:
    return ", ".join(f"{u['name']} {u['version']}" for u in data["units"])


def _cmd_release(args, root):
    sq, board = settings_file.load(root), BoardClient(root)
    if args.first == "finish":
        if not args.repo:
            raise SquadError("release finish needs the repo path, e.g. sandbox/api")
        data = release_finish(wiring.release_ports(sq, board), sq, args.repo)
        if "units" in data:
            return data, f"{args.repo}: {_units(data)}: tagged on main, develop synced, milestones closed"
        return data, f"{args.repo} {data['version']}: tagged on main, develop synced, milestone closed"
    if args.repo:
        raise SquadError("usage: release <repo> | release finish <repo>")
    data = release_start(wiring.release_ports(sq, board), sq, args.first)
    if "units" in data:
        return data, (f"{args.first}: {_units(data)}: PR #{data['pr']} open; merge it on GitHub, then "
                      f"'omi_squad.py release finish {args.first}'")
    return data, (f"{args.first} {data['version']}: PR #{data['pr']} open; merge it on GitHub, then "
                  f"'omi_squad.py release finish {args.first}'")


def _cmd_gate(args, root):
    """Recovery: gate the branch; when it passes and the item was stuck at the gate or review, go on like `run`."""
    sq, board = settings_file.load(root), BoardClient(root)
    if any(r["key"] == args.key for r in board.queue("list")):
        raise SquadError(f"{args.key} is in the merge queue: run merge")
    item = board.show(args.key)
    # Before gate() moves the stage. An item parked at review findings waits for main and is not stuck;
    # an item at stage `review` whose re-review died is stuck too, whatever `last_stop` still says.
    state = RunState(sq).load(args.key)
    stage = stage_before_wait(item, state)
    last_stop = state.get("last_stop")
    stuck = item["status"] != "blocked" and (
        stage == "gate" or (stage == "review" and not (item["stage"] == "waiting" and last_stop == "findings")))
    docker_images.ensure_image(sq)

    def restore():   # put back the stage and status gate() changed (a blocked item stays blocked)
        if item["stage"]:
            board.move_stage(args.key, item["stage"])
        if board.show(args.key)["status"] != item["status"]:
            board.move_status(args.key, item["status"])

    try:
        ok, text, _ = gate(wiring.pipeline_ports(sq, board), sq, args.key)
    except InfraError:
        restore()
        raise
    if ok and stuck:
        return _run_out(args, run_use.run, wiring.pipeline_ports(sq, board), sq, [args.key], start="review")
    restore()
    synced = run_use.finish(wiring.pipeline_ports(sq, board), sq, [])   # like run/merge: drain, sync and stop the containers when idle
    lines = [f"{s.key} {s.kind}: {s.detail}" for s in synced]
    code = 3 if any(s.kind == "infra" for s in synced) else \
        0 if ok and not any(map(needs_main, synced)) else EXIT_NEEDS_MAIN
    return ({"key": args.key, "ok": ok, "detail": text,
             "stops": [{"key": s.key, "kind": s.kind, "detail": s.detail} for s in synced]},
            "\n".join([f"{args.key} gate {'ok' if ok else 'FAIL'}\n{text}".strip(), *lines]),
            code)


def _cmd_merge(args, root):
    sq = settings_file.load(root)
    return _stops_out(merge_queued(wiring.pipeline_ports(sq, BoardClient(root)), sq))


# ---- parser -----------------------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="omi_squad.py", description="omi-squad: run an approved plan's tasks in Docker slots")
    parser.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(),
                        help="workspace folder (default CLAUDE_PROJECT_DIR, else cwd)")
    sub = parser.add_subparsers(dest="command")
    common = _Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="print JSON on stdout")

    def command(name, run, help_text):
        p = sub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(run=run)
        return p

    command("setup", _cmd_setup, "main's role file and skill deny list (never overwrites)")
    command("status", _cmd_status, "tasks with stage, attempts, tokens and cost; Docker resources; kept work")
    command("up", _cmd_up, "build the image if needed (containers start with their step)")
    command("init", _cmd_init, "check Docker and git, push develop to the hub, mark the plan's tasks ready") \
        .add_argument("plan", help="plan path relative to the workspace, as imported into the board")
    command("next", _cmd_next, "list tasks ready to run, with the suggested profile")
    command("sync", _cmd_sync, "fast-forward the host repo's develop from the hub").add_argument("repo", nargs="?")
    p = command("run", _cmd_run, "run tasks through dispatch, gate, review and merge until each stops (background)")
    p.add_argument("keys", nargs="*")
    p.add_argument("--wave", action="store_true", help="every ready task, up to max_parallel")
    p.add_argument("--profile"); p.add_argument("--model"); p.add_argument("--effort")
    p = command("fix", _cmd_fix, "resume the task's engineer with a message file, then gate, review, merge")
    p.add_argument("key"); p.add_argument("file")
    p.add_argument("--retry", action="store_true",
                   help="a task stopped at max_attempts: reset its attempts and resume the engineer")
    command("review-plan", _cmd_review_plan, "one quick review of a finished plan's whole diff (background)") \
        .add_argument("plan")
    p = command("quality-control", _cmd_quality_control,
                "quality-control <repo>: check finished features against their criteria (background); "
                "quality-control accept <repo> [--criterion ID ...] --reason TEXT: accept CANNOT_CHECK rows")
    p.add_argument("first", metavar="repo|accept"); p.add_argument("repo", nargs="?")
    p.add_argument("rest", nargs="*")
    p.add_argument("--criterion", action="append", default=[])
    p.add_argument("--reason")
    p = command("release", _cmd_release, "release <repo>: version, CHANGELOG, PR develop -> main; "
                                         "release finish <repo>: after the user merged it, tag and sync")
    p.add_argument("first", metavar="repo|finish"); p.add_argument("repo", nargs="?")
    command("gate", _cmd_gate, "run the gate on a task branch (recovery, debugging)").add_argument("key")
    command("merge", _cmd_merge, "merge every queued task (recovery)")
    command("collect", _cmd_collect, "record an item's finished agent runs and read its report (recovery)") \
        .add_argument("key")
    command("down", _cmd_down, "stop every container of the workspace (clean removes them)")
    command("clean", _cmd_clean, "remove everything the squad left in Docker (--all: images and build cache too)") \
        .add_argument("--all", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        root = Path(args.root)
        check_root(root)
        if args.command is None:
            raise SquadError("no command; see --help")
        data, text, *code = args.run(args, root)   # a handler may add its own exit code (stop points)
    except SquadError as exc:
        print(f"omi-squad: {exc}", file=sys.stderr)
        return 1
    except ConfigError as exc:
        print(f"omi-squad: {exc}", file=sys.stderr)
        return 2
    except InfraError as exc:
        print(str(exc) if str(exc) == docker_cli.DAEMON_DOWN else f"omi-squad: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)
    return code[0] if code else 0
