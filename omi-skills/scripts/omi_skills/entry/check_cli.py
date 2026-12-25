"""Command line: python omi-check.py [--root DIR] [--warn] [--json] [--summary] [--write-baseline] [--plan PATH]

Exit codes: 0 clean (or warn mode / --warn), 1 new violations, 2 invalid config.
"""
import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from omi_skills.architecture.adapters.go_imports import GoImports
from omi_skills.architecture.adapters.js_imports import JsImports
from omi_skills.architecture.adapters.python_imports import PythonImports
from omi_skills.architecture.adapters.web_imports import WebImports
from omi_skills.architecture.use_cases.check_plan import check_plan
from omi_skills.architecture.use_cases.check_go import check_go
from omi_skills.architecture.use_cases.check_web import check_web
from omi_skills.architecture.use_cases.check_tree import check_tree
from omi_skills.shared.adapters import state_store as store
from omi_skills.shared.adapters.file_source import FileSource
from omi_skills.shared.domain.config import SETTINGS_PATH, ConfigError
from omi_skills.shared.adapters.settings_file import load_config
from omi_skills.layout.use_cases.check_layout import check_layout
from omi_skills.database.adapters.migration_files import MigrationFiles
from omi_skills.database.adapters.state_files import StateFiles
from omi_skills.database.use_cases.accept_docs_state import accept_docs_state
from omi_skills.database.use_cases.check_dbproject import check_dbproject
from omi_skills.database.use_cases.check_migrations import check_migrations
from omi_skills.shared.domain.violation import Violation


@dataclass
class CheckResult:
    all: list[Violation] = field(default_factory=list)
    new: list[Violation] = field(default_factory=list)
    baselined: int = 0
    mode: str = "block"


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
    return CheckResult(all=found, new=new, baselined=baselined, mode=cfg.mode)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="omi-check", description="Check layout, naming and database conventions.")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--warn", action="store_true", help="report only, always exit 0")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--summary", action="store_true", help="count new violations per rule, with examples")
    p.add_argument("--write-baseline", action="store_true", help="accept all current violations")
    p.add_argument("--plan", metavar="PATH", help="check a plan's Create: paths against the layout")
    p.add_argument("--repo", metavar="PATH", help="the plan's repo folder (workspace-relative) for --plan")
    p.add_argument("--tasks", metavar="N,N,...", help="only check these task numbers in --plan")
    return p


def _print_summary(result: CheckResult, examples: int = 3) -> None:
    by_rule: dict[str, list[Violation]] = {}
    for v in result.new:
        by_rule.setdefault(v.rule, []).append(v)
    for rule, found in sorted(by_rule.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        print(f"{rule}: {len(found)}")
        for v in found[:examples]:
            print(f"  {v.format()}")
    print(f"omi-check: {len(result.new)} new violation(s) ({result.baselined} in baseline)")


def _run_plan(root: Path, plan_path: str, repo: str | None = None, tasks: set[int] | None = None) -> int:
    """`--plan PATH`: print one line per finding; exit 1 when any, 0 when the rules are off."""
    cfg = load_config(root)
    if cfg is None:
        print("architecture rules off")
        return 0
    declared = any(app.layers is not None for app in cfg.apps)
    if not cfg.architecture and not declared:
        print("architecture rules off")
        return 0
    try:
        text = Path(plan_path).read_text(encoding="utf-8")
    except OSError as e:
        print(f"omi-check: cannot read plan {plan_path}: {e.strerror or e}", file=sys.stderr)
        return 2
    findings = check_plan(cfg, text, FileSource(), repo=repo, tasks=tasks,
                          declared_only=not cfg.architecture)
    for task, path, problem, fix in findings:
        print(f"Task {task}: {path}: {problem} → {fix}")
    return 1 if findings else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.plan:
        try:
            task_set = {int(x) for x in args.tasks.split(",") if x.strip()} if args.tasks else None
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
        print(json.dumps({"new": [v.as_dict() for v in result.new], "baselined": result.baselined}, ensure_ascii=False))
    elif args.summary:
        _print_summary(result)
    else:
        for v in result.new:
            print(v.format())
        if result.new:
            print(f"omi-check: {len(result.new)} new violation(s) ({result.baselined} in baseline)")
        else:
            print(f"omi-check: OK ({result.baselined} in baseline)")
    blocking = result.new and result.mode == "block" and not args.warn
    return 1 if blocking else 0
