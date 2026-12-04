"""omi-squad CLI: commands map to feature modules; errors become one stderr line and an exit code.

Exit codes: 0 done, 1 user error, 2 root/config error, 3 infrastructure error, 10 stopped where main must decide.
"""
import argparse
import os
import sys
from pathlib import Path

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


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="omi_squad.py", description="omi-squad: run an approved plan's tasks in Docker slots")
    parser.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(),
                        help="workspace folder (default CLAUDE_PROJECT_DIR, else cwd)")
    parser.add_subparsers(dest="command")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        check_root(Path(args.root))
        if args.command is None:
            raise SquadError("no command; see --help")
    except SquadError as exc:
        print(f"omi-squad: {exc}", file=sys.stderr)
        return 1
    except ConfigError as exc:
        print(f"omi-squad: {exc}", file=sys.stderr)
        return 2
    except InfraError as exc:
        print(str(exc) if str(exc).startswith("Docker daemon") else f"omi-squad: {exc}", file=sys.stderr)
        return 3
    return 0
