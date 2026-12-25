"""omi-lint command: one dispatcher over the check, plan, baseline and database tools.

    omi-lint.py check [--root DIR] [--warn] [--json] [--summary] [--write-baseline]
                                              [--plan PATH] [--repo PATH] [--tasks N,N,...]
    omi-lint.py plan PATH [--root DIR] [--repo PATH] [--tasks N,N,...]
    omi-lint.py baseline [--root DIR]
    omi-lint.py db docs|entry|plan-check ...

Each subcommand calls the code behind the old script and keeps its exit codes. `check` with
`--plan` is the old form; `plan PATH` is the same job. `baseline` is `--write-baseline`.
`db docs`, `db entry` and `db plan-check` are omi_db_docs.py, omi_db_entry.py and
omi_db_plan_check.py. No command prints the help and exits 2: a bare `omi-lint.py` shows the
help and exits 0, and a missing job is a one-line usage error that exits 2 without the help.
"""
import argparse
import os
import sys
from pathlib import Path

from omi_lint.entry import check_cli
from omi_lint.entry import db_docs_cli
from omi_lint.entry import db_entry_cli
from omi_lint.entry import db_plan_check_cli


def _root_default() -> str:
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def _check_parser(prog: str = "omi-lint.py check") -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=prog, description="Check layout, naming and database conventions.", add_help=False)
    p.add_argument("--root", default=_root_default())
    p.add_argument("--warn", action="store_true", help="report only, always exit 0")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--summary", action="store_true", help="count new violations per rule, with examples")
    p.add_argument("--write-baseline", action="store_true", help="accept all current violations")
    p.add_argument("--plan", metavar="PATH", help="check a plan's Create: paths against the layout")
    p.add_argument("--repo", metavar="PATH", help="the plan's repo folder (workspace-relative) for --plan")
    p.add_argument("--tasks", metavar="N,N,...", help="only check these task numbers in --plan")
    return p


def _run_check(args) -> int:
    # The old script's own parser, so arguments and exit codes stay identical; the off line is
    # added only here (see check_cli.main's report_off flag), never by the old script.
    return check_cli.main([
        "--root", args.root,
        * (["--warn"] if args.warn else []),
        * (["--json"] if args.json else []),
        * (["--summary"] if args.summary else []),
        * (["--write-baseline"] if args.write_baseline else []),
        * (["--plan", args.plan] if args.plan else []),
        * (["--repo", args.repo] if args.repo else []),
        * (["--tasks", args.tasks] if args.tasks else []),
    ], report_off=True)


def _run_plan(args) -> int:
    # `plan PATH` is the old `--plan PATH` job; its output already says when the rules are off.
    argv = ["--root", args.root, "--plan", args.path]
    if args.repo:
        argv += ["--repo", args.repo]
    if args.tasks:
        argv += ["--tasks", args.tasks]
    return check_cli.main(argv)


def _run_baseline(args) -> int:
    return check_cli.main(["--root", args.root, "--write-baseline"])


def _run_db_docs(args) -> int:
    argv = ["--root", args.root]
    if args.app:
        argv += ["--app", args.app]
    if args.tables:
        argv += ["--tables", args.tables]
    if args.list:
        argv += ["--list"]
    return db_docs_cli.main(argv)


def _run_db_entry(args) -> int:
    argv = ["--root", args.root]
    if args.app:
        argv += ["--app", args.app]
    if args.check:
        argv += ["--check"]
    return db_entry_cli.main(argv)


def _run_db_plan_check(args) -> int:
    return db_plan_check_cli.main([args.path] if args.path else [])


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="omi-lint.py",
                                  description="omi-lint: layout, architecture and database rules.")
    sub = p.add_subparsers(dest="command")

    check_p = sub.add_parser("check", parents=[_check_parser()], help="check conventions (--json, --summary, --warn)")
    check_p.set_defaults(run=_run_check)

    plan_p = sub.add_parser("plan", help="check a plan's Create: paths against the layout")
    plan_p.add_argument("path", metavar="PATH")
    plan_p.add_argument("--root", default=_root_default())
    plan_p.add_argument("--repo", metavar="PATH", help="the plan's repo folder (workspace-relative)")
    plan_p.add_argument("--tasks", metavar="N,N,...", help="only check these task numbers")
    plan_p.set_defaults(run=_run_plan)

    baseline_p = sub.add_parser("baseline", help="accept all current violations into the baseline")
    baseline_p.add_argument("--root", default=_root_default())
    baseline_p.set_defaults(run=_run_baseline)

    db_p = sub.add_parser("db", help="database tools: docs, entry, plan-check")
    db_sub = db_p.add_subparsers(dest="db_command")

    docs_p = db_sub.add_parser("docs", help="print the erDiagram of the project's database")
    docs_p.add_argument("--root", default=_root_default())
    docs_p.add_argument("--app", help="app path, when more than one app has a database")
    docs_p.add_argument("--tables", help="comma-separated tables to draw (relationships to others are kept)")
    docs_p.add_argument("--list", action="store_true", help="print table names only")
    docs_p.set_defaults(run=_run_db_docs)

    entry_p = db_sub.add_parser("entry", help="write a PostgreSQL database project's schema.sql in load order")
    entry_p.add_argument("--root", default=_root_default())
    entry_p.add_argument("--app", help="database project path, when there is more than one")
    entry_p.add_argument("--check", action="store_true", help="exit 1 when schema.sql is out of date")
    entry_p.set_defaults(run=_run_db_entry)

    plan_check_p = db_sub.add_parser("plan-check", help="flag risky statements in a generated deploy script")
    plan_check_p.add_argument("path", metavar="PATH", nargs="?")
    plan_check_p.set_defaults(run=_run_db_plan_check)

    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    parser = build_parser()
    if not argv:
        parser.print_help()
        return 0
    # A bare subcommand with no job (`db`, `db docs` with nothing to do is still a job) must not
    # print the help and exit 2: name the missing job in one line instead.
    if argv[0] == "db" and len(argv) < 2:
        print("omi-lint: db needs a command: docs, entry or plan-check", file=sys.stderr)
        return 2
    if argv[0] not in ("-h", "--help", "check", "plan", "baseline", "db"):
        print(f"omi-lint: unknown command '{argv[0]}'", file=sys.stderr)
        return 2
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        # argparse exits 0 for -h/--help (kept) and 2 for bad values; a bad value here is a
        # usage error, not a rule verdict, so report it in one line without the help text.
        if e.code in (0, None):
            return 0
        print("omi-lint: invalid arguments", file=sys.stderr)
        return 2
    run = getattr(args, "run", None)
    if run is None:
        parser.print_help()
        return 0
    return run(args)
