"""omi-board CLI: commands map to feature modules; output is a table or, with --json, JSON on stdout."""
import argparse
import json
import os
import sys
from pathlib import Path

from . import store
from .store import BoardError, RootError


class _Parser(argparse.ArgumentParser):
    """Usage errors are user errors: exit 1 with one line, like every other bad value."""

    def error(self, message):
        raise BoardError(message)


def _common() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print JSON on stdout")
    common.add_argument("--actor", default="main", help="who makes the change (item_events.actor)")
    return common


def _cmd_backup(args, root: Path):
    path = store.backup(root)
    return {"path": path.as_posix()}, path.as_posix()


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="omi_board.py", description="omi-board: the workspace task store")
    parser.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(),
                        help="workspace folder (default CLAUDE_PROJECT_DIR, else cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    common = _common()
    sub.add_parser("backup", parents=[common], help="copy board.db into .omi/board/backups/").set_defaults(run=_cmd_backup)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        root = Path(args.root)
        data, text = args.run(args, root)
    except BoardError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 1
    except RootError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)
    return 0
