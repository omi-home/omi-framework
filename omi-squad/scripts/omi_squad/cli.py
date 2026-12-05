"""omi-squad CLI: commands map to feature modules; errors become one stderr line and an exit code.

Exit codes: 0 done, 1 user error, 2 root/config error, 3 infrastructure error, 10 stopped where main must decide.
Each handler gets (args, root) and returns (json data, text).
"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import config, docker, hub, runs
from .board import Board
from .config import ConfigError, InfraError, SquadError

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
    started = docker.up(config.load(root))
    return {"started": started}, f"started {', '.join(started)}" if started else "all slots already running"


def _cmd_down(args, root):
    docker.down(config.load(root))
    return {"down": True}, "slots and volumes removed"


def _cmd_clean(args, root):
    removed = docker.clean(config.load(root), args.all)
    return {"removed": removed, "kept": []}, "\n".join(removed) or "nothing to remove"


def _cmd_init(args, root):
    data = hub.init(config.load(root), Board(root), Path(args.plan).as_posix())
    return data, f"repos {', '.join(data['repos'])}; ready {', '.join(data['ready']) or '-'}"


def _cmd_next(args, root):
    data = hub.next_tasks(config.load(root), Board(root))
    return data, "\n".join(f"{t['key']}  {t['profile']}  {t['title']}" for t in data) or "(nothing ready)"


def _cmd_sync(args, root):
    sq = config.load(root)
    data = {repo: hub.sync(sq, repo) for repo in ([args.repo] if args.repo else hub.repos(sq))}
    return data, "\n".join(f"{repo} develop at {sha[:10]}" for repo, sha in data.items())


OUTCOME_EXIT = {"ok": 0, "merged": 0, "infra": 3}


def _outcome_out(key, kind, detail):
    """One stop line; exit 0 when nothing needs main, 3 for infrastructure, 10 when main must decide."""
    text = f"{key} {kind}" + (f": {detail}" if detail else "")
    return {"key": key, "kind": kind, "detail": detail}, text, OUTCOME_EXIT.get(kind, EXIT_NEEDS_MAIN)


def _cmd_collect(args, root):
    outcome = runs.collect(config.load(root), Board(root), args.key)
    return _outcome_out(args.key, outcome.kind, outcome.detail)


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

    command("up", _cmd_up, "build the image if needed and start the slots")
    command("init", _cmd_init, "check Docker and git, push develop to the hub, mark the plan's tasks ready") \
        .add_argument("plan", help="plan path relative to the workspace, as imported into the board")
    command("next", _cmd_next, "list tasks ready to run, with the suggested profile")
    command("sync", _cmd_sync, "fast-forward the host repo's develop from the hub").add_argument("repo", nargs="?")
    command("collect", _cmd_collect, "record an item's finished agent runs and read its report (recovery)") \
        .add_argument("key")
    command("down", _cmd_down, "remove the slots and their volumes")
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
        print(str(exc) if str(exc) == docker.DAEMON_DOWN else f"omi-squad: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)
    return code[0] if code else 0
