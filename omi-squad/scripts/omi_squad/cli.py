"""omi-squad CLI: commands map to feature modules; errors become one stderr line and an exit code.

Exit codes: 0 done, 1 user error, 2 root/config error, 3 infrastructure error, 10 stopped where main must decide.
Each handler gets (args, root) and returns (json data, text).
"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import config, docker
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
        data, text = args.run(args, root)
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
    return 0
