"""omi-squad CLI: commands map to feature use cases; errors become one stderr line and an exit code.

Exit codes: 0 done, 1 user error, 2 root/config error, 3 infrastructure error, 10 stopped where main must decide.
Each handler gets (args, root) and returns (json data, text).
"""
import argparse
import json
import os
import sys
from pathlib import Path

from ...shared.adapters.docker import cli as docker_cli
from ...shared.domain.errors import ConfigError, InfraError, SquadError
from . import docker_commands, plan_commands, release_commands, review_commands, task_commands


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
    sub = parser.add_subparsers(dest="command")
    common = _Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="print JSON on stdout")

    def command(name, run, help_text):
        p = sub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(run=run)
        return p

    command("setup", docker_commands._cmd_setup, "main's role file and skill deny list (never overwrites)")
    command("status", plan_commands._cmd_status, "tasks with stage, attempts, tokens and cost; Docker resources; kept work")
    command("up", docker_commands._cmd_up, "build the image if needed (containers start with their step)")
    command("init", plan_commands._cmd_init, "check Docker and git, push develop to the hub, mark the plan's tasks ready") \
        .add_argument("plan", help="plan path relative to the workspace, as imported into the board")
    p = command("next", plan_commands._cmd_next, "list tasks ready to run, with the suggested profile")
    p.add_argument("--plan", metavar="PLAN", help="only this plan's tasks")
    command("sync", plan_commands._cmd_sync, "fast-forward the host repo's develop from the hub").add_argument("repo", nargs="?")
    p = command("run", task_commands._cmd_run, "run tasks through dispatch, gate, review and merge until each stops (background)")
    p.add_argument("keys", nargs="*")
    p.add_argument("--wave", action="store_true", help="every ready task, up to max_parallel")
    p.add_argument("--plan", metavar="PLAN", help="with --wave: only this plan's tasks")
    p.add_argument("--profile"); p.add_argument("--model"); p.add_argument("--effort")
    p = command("fix", task_commands._cmd_fix, "resume the task's engineer with a message file, then gate, review, merge")
    p.add_argument("key"); p.add_argument("file")
    p.add_argument("--profile", help="resume on this engineer profile instead of the task's last one")
    p.add_argument("--retry", action="store_true",
                   help="a task stopped at max_attempts: reset its attempts and resume the engineer")
    command("split", task_commands._cmd_split, "hand a stopped item's work over to its first sub-task").add_argument("key")
    p = command("review-draft", review_commands._cmd_review_draft,
                "review a draft plan before its approval (background)")
    p.add_argument("plan")
    p.add_argument("--repo", required=True, help="repo path the plan's tasks belong to, e.g. sandbox/api")
    p.add_argument("--answers", help="answers file, one line per finding")
    command("review-plan", review_commands._cmd_review_plan, "one quick review of a finished plan's whole diff (background)") \
        .add_argument("plan")
    p = command("quality-control", review_commands._cmd_quality_control,
                "quality-control <repo>: check finished features against their criteria (background); "
                "quality-control accept <repo> [--criterion ID ...] --reason TEXT: accept CANNOT_CHECK rows")
    p.add_argument("first", metavar="repo|accept"); p.add_argument("repo", nargs="?")
    p.add_argument("rest", nargs="*")
    p.add_argument("--criterion", action="append", default=[])
    p.add_argument("--reason")
    p = command("release", release_commands._cmd_release, "release <repo>: version, CHANGELOG, PR develop -> main; "
                                         "release finish <repo>: after the user merged it, tag and sync")
    p.add_argument("first", metavar="repo|finish"); p.add_argument("repo", nargs="?")
    command("gate", task_commands._cmd_gate, "run the gate on a task branch (recovery, debugging)").add_argument("key")
    command("merge", task_commands._cmd_merge, "merge every queued task (recovery)")
    command("collect", task_commands._cmd_collect, "record an item's finished agent runs and read its report (recovery)") \
        .add_argument("key")
    command("down", docker_commands._cmd_down, "stop every container of the workspace (clean removes them)")
    command("clean", docker_commands._cmd_clean, "remove everything the squad left in Docker (--all: images and build cache too)") \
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
