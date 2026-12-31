"""omi-board CLI: commands map to feature modules; output is a table or, with --json, JSON on stdout.

Each handler gets (args, conn, root) inside one BEGIN IMMEDIATE transaction and returns (json data, text).
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from ...shared.adapters.sqlite.connection import open_board, transaction
from ...shared.domain.errors import BoardError, RootError
from . import (account_commands, board_commands, coordination_commands, doc_commands, feedback_commands,
               field_feedback_commands, finding_commands, item_commands, plan_commands, profile_commands,
               run_commands, settings_commands)
from .board_commands import _cmd_backup
from .item_commands import _cmd_delete, _cmd_template
from .plan_commands import _cmd_files_check


class _Parser(argparse.ArgumentParser):
    """Usage errors are user errors: exit 1 with one line, like every other bad value. A `--file`
    value is the one exception: argparse type errors on it exit 2 (see _file_arg)."""

    def error(self, message):
        # Only _file_arg's own error (edit --file) is a usage error (exit 2); every other bad
        # value exits 1 -- including `finding add --file` with no value and unrecognized --file.
        if "argument --file: '" in message and "must be <create|modify|test>" in message:
            raise RootError(message)
        raise BoardError(message)


def _command(sub, common, name, run, help_text):
    p = sub.add_parser(name, parents=[common], help=help_text)
    p.set_defaults(run=run)
    return p


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="omi_board.py", description="omi-board: the workspace task store")
    parser.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(),
                        help="workspace folder (default CLAUDE_PROJECT_DIR, else cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    common = _Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="print JSON on stdout")
    common.add_argument("--actor", default="main", help="who makes the change (item_events.actor)")

    def command(name, run, help_text):
        return _command(sub, common, name, run, help_text)

    board_commands.register(sub, common, command)
    item_commands.register(sub, common, command)
    board_commands.register_milestone(sub, common, command)
    plan_commands.register(sub, common, command)
    coordination_commands.register(sub, common, command)
    run_commands.register(sub, common, command)
    finding_commands.register(sub, common)
    field_feedback_commands.register(sub, common)
    feedback_commands.register(sub, common)
    doc_commands.register(sub, common)
    squad = sub.add_parser("squad-config", help="omi-squad settings, accounts and profiles (secrets by stdin)")
    ssub = squad.add_subparsers(dest="squad_action", required=True)
    settings_commands.register(ssub, common)
    account_commands.register(ssub, common)
    profile_commands.register(ssub, common)
    settings_commands.register_import_setting(ssub, common)
    return parser


def _run(args, root: Path):
    if args.run in (_cmd_backup, _cmd_delete, _cmd_template, _cmd_files_check):   # backup and delete open their own connection; template and files-check need no board
        return args.run(args, None, root)
    conn = open_board(root)
    try:
        if args.run is account_commands._cmd_sc_account_refresh or getattr(args, "fetch", False):   # never hold the lock while waiting
            return args.run(args, conn, root)
        with transaction(conn):
            return args.run(args, conn, root)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        if args.command == "web":   # like backup, it opens its own (read-only) connections
            from ..web.server import serve
            serve(Path(args.root), args.port, not args.no_open)
            return 0
        data, text = _run(args, Path(args.root))
    except BoardError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 1
    except RootError as exc:
        print(f"omi-board: {exc}", file=sys.stderr)
        return 2
    except sqlite3.OperationalError as exc:
        if "locked" not in str(exc) and "busy" not in str(exc):
            raise
        print(f"omi-board: database busy, retry: {exc}", file=sys.stderr)
        return 3   # another process held the write lock past busy_timeout; nothing was written
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)
    return 0
