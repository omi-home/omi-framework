"""Command line: python omi-check.py [--root DIR] [--warn] [--json] [--summary] [--write-baseline] [--plan PATH] [--task FILE]

Exit codes: 0 clean (or warn mode / --warn), 1 new violations, 2 invalid config. With `--task`
the committed change of `<root>/<task.repo>` is judged too and blocks in every mode, but for what a
`Ruling:` line of the report excuses (`ruled`); without an `.omi/omi-setting.json` the tree check is
skipped but the change is still judged.
"""
import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from omi_lint.architecture.adapters.go_imports import GoImports
from omi_lint.architecture.adapters.js_imports import JsImports
from omi_lint.architecture.adapters.python_imports import PythonImports
from omi_lint.architecture.adapters.web_imports import WebImports
from omi_lint.architecture.use_cases.check_plan import check_plan
from omi_lint.change.adapters.git_change import GitChange
from omi_lint.change.adapters.shell import LocalShell
from omi_lint.change.domain.groups import clean_groups, group_of
from omi_lint.change.domain.task_file import LintTask, parse_task
from omi_lint.change.domain.touched import touched_apps, touched_commands
from omi_lint.change.use_cases.check_change import check_change
from omi_lint.change.use_cases.run_linters import run_linters
from omi_lint.architecture.use_cases.check_go import check_go
from omi_lint.architecture.use_cases.check_web import check_web
from omi_lint.architecture.use_cases.check_tree import check_tree
from omi_lint.shared.adapters import state_store as store
from omi_lint.shared.adapters.file_source import FileSource
from omi_lint.shared.domain.config import SETTINGS_PATH, App, ConfigError
from omi_lint.shared.adapters.settings_file import load_config
from omi_lint.layout.use_cases.check_layout import check_layout
from omi_lint.layout.use_cases.check_plan_names import check_plan_names, unregistered
from omi_lint.database.adapters.migration_files import MigrationFiles
from omi_lint.database.adapters.state_files import StateFiles
from omi_lint.database.use_cases.accept_docs_state import accept_docs_state
from omi_lint.database.use_cases.check_dbproject import check_dbproject
from omi_lint.database.use_cases.check_migrations import check_migrations
from omi_lint.shared.domain.violation import Violation


@dataclass
class CheckResult:
    all: list[Violation] = field(default_factory=list)
    new: list[Violation] = field(default_factory=list)
    baselined: int = 0
    mode: str = "block"
    off: list[str] = field(default_factory=list)
    apps: list[App] = field(default_factory=list)


def run_check(root: Path, update_state: bool = True) -> CheckResult | None:
    """None when the project has no config. Raises ConfigError."""
    cfg = load_config(Path(root))
    if cfg is None:
        return None
    migration_files = MigrationFiles()
    state_files = StateFiles()
    found = (check_layout(cfg, FileSource())
             + check_dbproject(cfg, FileSource())
             + check_migrations(cfg, migration_files, state_files, update_state))
    if cfg.architecture:
        found += check_tree(cfg, FileSource(), PythonImports(), JsImports())
        found += check_go(cfg, FileSource(), GoImports())
        found += check_web(cfg, FileSource(), WebImports())
    elif any(app.layers is not None for app in cfg.apps):
        found += check_go(cfg, FileSource(), GoImports(), declared_only=True)
    found = sorted(found, key=lambda v: (v.path, v.line or 0, v.rule, v.problem))
    new, baselined = store.filter_new(cfg.root, found)
    off = [] if cfg.architecture else ["architecture"]
    return CheckResult(all=found, new=new, baselined=baselined, mode=cfg.mode, off=off,
                       apps=cfg.apps)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="omi-check", description="Check layout, naming and database conventions.")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--warn", action="store_true", help="report only, always exit 0")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--summary", action="store_true", help="count new violations per rule, with examples")
    p.add_argument("--write-baseline", action="store_true", help="accept all current violations")
    p.add_argument("--plan", metavar="PATH", help="check a plan's Create: paths against the layout")
    p.add_argument("--task", metavar="FILE", help="judge the committed change against a lint.json task file")
    p.add_argument("--repo", metavar="PATH", help="the plan's repo folder (workspace-relative) for --plan")
    p.add_argument("--tasks", metavar="N,N,...", help="only check these task numbers in --plan")
    return p


def _print_summary(result: CheckResult, examples: int = 3, report_off: bool = False) -> None:
    by_rule: dict[str, list[Violation]] = {}
    for v in result.new:
        by_rule.setdefault(v.rule, []).append(v)
    for rule, found in sorted(by_rule.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        print(f"{rule}: {len(found)}")
        for v in found[:examples]:
            print(f"  {v.format()}")
    print(f"omi-check: {len(result.new)} new violation(s) ({result.baselined} in baseline)")
    if report_off:
        for name in result.off:
            print(f"{name}: off (skills.{name})")


def _run_plan(root: Path, plan_path: str, repo: str | None = None,
              tasks: set[int | str] | None = None) -> int:
    """`--plan PATH`: print one line per finding; exit 1 when there is one."""
    if repo in ("", ".", "./"):
        repo = None
    cfg = load_config(root)
    if cfg is None:
        print("architecture rules off")
        return 0
    try:
        text = Path(plan_path).read_text(encoding="utf-8")
    except OSError as e:
        print(f"omi-check: cannot read plan {plan_path}: {e.strerror or e}", file=sys.stderr)
        return 2
    declared = any(app.layers is not None for app in cfg.apps)
    findings = []
    if cfg.architecture or declared:
        findings = check_plan(cfg, text, FileSource(), repo=repo, tasks=tasks,
                              declared_only=not cfg.architecture)
    named = {path for _, path, _, _ in findings}
    findings += check_plan_names(cfg, text, FileSource(), repo=repo, tasks=tasks, skip=named)
    for task, path, problem, fix in findings:
        print(f"Task {task}: {path}: {problem} → {fix}")
    if not cfg.architecture and any(app.stack != "database" and app.layers is None for app in cfg.apps):
        print("warning: architecture rules off: layers, flat files and mirrored tests are not checked "
              "(skills.architecture)")
    outside = unregistered(cfg, text, FileSource(), repo=repo, tasks=tasks)
    if outside:
        print(f"warning: outside every app of skills.apps, not checked: {', '.join(outside)}; "
              "register the app with the setup skill first")
    return 1 if findings else 0


# The stacks the architecture rules read; a database app has no code for them.
_ARCHITECTURE_STACKS = {"plugin", "python", "go", "react", "nextjs", "typescript"}


def _groups_ran(task: LintTask, result: CheckResult | None, report: str | None,
                commands: list, touched: list[App]) -> tuple[set[str], list[str]]:
    """(the groups that ran in full, the groups that are off) of a change check."""
    ran, off = {"scope"}, []
    if result is not None:
        ran.add("layout")
        off += result.off
        stacks = {app.stack for app in touched} - {"database"}
        if "architecture" not in result.off and stacks:
            (ran.add if stacks <= _ARCHITECTURE_STACKS else off.append)("architecture")
        if any(app.database for app in result.apps):
            ran.add("database")
    # A part turned off by `allow` puts its group in neither list.
    if not task.allow & {"tests", "comments"}:
        ran.add("losses")
    if "tests" not in task.allow:
        ran.add("tests")
    if "proof" not in task.allow:
        (off.append if report is None else ran.add)("proof")
    (ran.add if commands else off.append)("linters")
    return ran, off


def _run_task(root: Path, task_path: str, args) -> int:
    """`--task FILE`: the tree's lines, then the change's, under `omi-lint:`; a change violation
    blocks in every mode, and the tree blocks as it does without `--task`."""
    try:
        task = parse_task(Path(task_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        print(f"omi-lint: cannot read task {task_path}: {getattr(e, 'strerror', None) or e}", file=sys.stderr)
        return 2
    except ConfigError as e:
        print(f"omi-lint: {e}", file=sys.stderr)
        return 2
    try:
        result = run_check(root, update_state=False)
        source = GitChange(root / task.repo, task.base)
        report = None
        if args._report_off:   # `omi-check.py` never judges the report
            try:
                report = Path(task.report).read_text(encoding="utf-8")
            except FileNotFoundError:
                pass
            except (OSError, UnicodeDecodeError) as e:
                print(f"omi-lint: cannot read report {task.report}: {getattr(e, 'strerror', None) or e}",
                      file=sys.stderr)
                return 2
        change = check_change(task, source, report)
        changed = source.changed()
        # Only `omi-lint.py` runs the project's commands: `omi-check.py` keeps its output and exit code.
        commands = (touched_commands(result.apps, task.repo, changed)
                    if args._report_off and result is not None else [])
        touched = touched_apps(result.apps, task.repo, changed) if result is not None else []
    except ConfigError as e:
        print(f"omi-lint: {e}", file=sys.stderr)
        return 2
    if change.uncommitted:
        print(f"omi-lint: {change.uncommitted} uncommitted file(s) not checked: commit first", file=sys.stderr)
    # Last, and whatever else the change broke.
    violations = change.violations + run_linters(commands, LocalShell(root))
    # An excused file outside Files is still in `violations` (the squad stops for main on it), but blocks nothing.
    refusing = [v for v in violations if v not in change.ruled]
    ran, off = _groups_ran(task, result, report, commands, touched)
    mode = result.mode if result is not None else "block"
    if args.json:
        payload = {"new": [], "baselined": 0, "change": [v.as_dict() for v in violations],
                   "auto_scope": change.auto_scope, "mode": mode}
        if result is not None:
            payload["new"] = [v.as_dict() for v in result.new]
            payload["baselined"] = result.baselined
        if args._report_off:
            found = violations + change.ruled + (result.new if result is not None else [])
            payload["clean"] = clean_groups(ran, {group_of(v.rule) for v in found})
            payload["ruled"] = [v.as_dict() for v in change.ruled]
            payload["unproven"] = [v.as_dict() for v in change.unproven]
            if off:
                payload["off"] = off
        print(json.dumps(payload, ensure_ascii=False))
    else:
        if result is not None:
            for v in result.new:
                print(v.format())
        for v in violations + [v for v in change.ruled if v not in violations]:
            print(v.format() + (" (explained by a Ruling line)" if v in change.ruled else ""))
        if refusing:
            print(f"omi-lint: {len(refusing)} violation(s) in the change")
        else:
            print("omi-lint: the change is OK")
        if args._report_off:
            for name in off:
                # Only a group the settings turn off names its key.
                key = f" (skills.{name})" if result is not None and name in result.off else ""
                print(f"{name}: off{key}")
            for v in change.unproven:
                print(v.format() + " (not refused)")
    tree_blocks = bool(result is not None and result.new and result.mode == "block" and not args.warn)
    return 1 if refusing or tree_blocks else 0


def main(argv: list[str] | None = None, report_off: bool = False) -> int:
    args = _parser().parse_args(argv)
    if args.task and (args.plan or args.write_baseline or args.summary):
        _parser().error("--task cannot be used with --plan, --write-baseline or --summary")
    if args.task:
        args._report_off = report_off
        return _run_task(Path(args.root), args.task, args)
    if args.plan:
        try:
            task_set = ({x if re.fullmatch(r"\d+\.\d+", x) else int(x)
                         for x in args.tasks.split(",") if x.strip()} if args.tasks else None)
            return _run_plan(Path(args.root), args.plan, repo=args.repo, tasks=task_set)
        except ConfigError as e:
            print(f"omi-check: {e}", file=sys.stderr)
            return 2
    try:
        result = run_check(Path(args.root))
    except ConfigError as e:
        print(f"omi-check: {e}", file=sys.stderr)
        return 2
    if result is None:
        print(f"omi-check: no {SETTINGS_PATH} (skills) in {args.root}; nothing to check")
        return 0
    if args.write_baseline:
        keys = [v.key for v in result.all if v.rule != "db-docs"]
        store.write_baseline(Path(args.root), keys)
        accept_docs_state(load_config(Path(args.root)), MigrationFiles(), StateFiles())
        print(f"omi-check: baseline written ({len(keys)}); migrations and docs accepted as in step")
        return 0
    if args.json:
        payload: dict = {"new": [v.as_dict() for v in result.new], "baselined": result.baselined}
        if report_off and result.off:
            payload["off"] = result.off
        print(json.dumps(payload, ensure_ascii=False))
    elif args.summary:
        _print_summary(result, report_off=report_off)
    else:
        for v in result.new:
            print(v.format())
        if result.new:
            print(f"omi-check: {len(result.new)} new violation(s) ({result.baselined} in baseline)")
        else:
            print(f"omi-check: OK ({result.baselined} in baseline)")
        if report_off:
            for name in result.off:
                print(f"{name}: off (skills.{name})")
    blocking = result.new and result.mode == "block" and not args.warn
    return 1 if blocking else 0
