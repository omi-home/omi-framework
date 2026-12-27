"""omi-lint command: one dispatcher over the check, plan, baseline and database tools.

    omi-lint.py check [--root DIR] [--warn] [--json] [--summary] [--write-baseline]
                                              [--plan PATH] [--repo PATH] [--tasks N,N,...] [--task FILE]
    omi-lint.py untested --task FILE --app PATH --coverage FILE [--root DIR] [--json]
    omi-lint.py plan PATH [--root DIR] [--repo PATH] [--tasks N,N,...]
    omi-lint.py baseline [--root DIR]
    omi-lint.py db docs|entry|plan-check ...

Each subcommand calls the code behind the old script and keeps its exit codes. `check` with
`--plan` is the old form; `plan PATH` is the same job. `baseline` is `--write-baseline`.
`db docs`, `db entry` and `db plan-check` are omi_db_docs.py, omi_db_entry.py and
omi_db_plan_check.py. Called without a command (`omi-lint.py` or `omi-lint.py db` alone) it
prints the help and exits 2; `--help` exits 0.
"""
import argparse
import os
import sys

from omi_lint.entry import check_cli
from omi_lint.entry import db_docs_cli
from omi_lint.entry import db_entry_cli
from omi_lint.entry import db_plan_check_cli
from omi_lint.entry import untested_cli


def _root_default() -> str:
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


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


def _run_db_plan_check(args) -> int:
    return db_plan_check_cli.main([args.path] if args.path else [])


def _help_run(parser):
    def run(args) -> int:
        parser.print_help(sys.stderr)
        return 2
    return run


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="omi-lint.py",
                                  description="omi-lint: layout, architecture and database rules.")
    sub = p.add_subparsers(dest="command")

    sub.add_parser("check", help="check conventions and a change (--json, --summary, --warn, --task FILE)")
    sub.add_parser("untested", help="name the added lines no test runs (a report, exits 0)")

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
    db_p.set_defaults(run=_help_run(db_p))
    db_sub = db_p.add_subparsers(dest="db_command")
    db_sub.add_parser("docs", help="print the erDiagram of the project's database")
    db_sub.add_parser("entry", help="write a PostgreSQL database project's schema.sql in load order")

    plan_check_p = db_sub.add_parser("plan-check", help="flag risky statements in a generated deploy script")
    plan_check_p.add_argument("path", metavar="PATH", nargs="?")
    plan_check_p.set_defaults(run=_run_db_plan_check)

    p.set_defaults(run=_help_run(p))
    return p


def _forwarded(argv: list[str]):
    """(cli_main, rest) for the commands whose old parser owns the arguments, else None.

    `check`, `untested`, `db docs` and `db entry` pass the remaining argv straight on, so a new option
    there is added in one place only (the old script's parser) and `--help` shows it.
    """
    if argv[:1] == ["check"]:
        return check_cli.main, argv[1:]
    if argv[:1] == ["untested"]:
        return untested_cli.main, argv[1:]
    if len(argv) > 1 and argv[0] == "db" and argv[1] == "docs":
        return db_docs_cli.main, argv[2:]
    if len(argv) > 1 and argv[0] == "db" and argv[1] == "entry":
        return db_entry_cli.main, argv[2:]
    return None


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    forwarded = _forwarded(argv)
    try:
        if forwarded is not None:
            cli_main, rest = forwarded
            kwargs = {"report_off": True} if cli_main is check_cli.main else {}
            return cli_main(rest, **kwargs)
        parser = build_parser()
        args = parser.parse_args(argv)
    except SystemExit as e:
        # argparse exits 0 for -h/--help and 2 for a bad command or arguments;
        # either way the exit code is the verdict.
        return int(e.code or 0)
    return args.run(args)
