"""Command line: python omi-check.py [--root DIR] [--warn] [--json] [--summary] [--write-baseline]

Exit codes: 0 clean (or warn mode / --warn), 1 new violations, 2 invalid config.
"""
import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import store
from .architecture.use_cases.check_tree import check_tree
from .config import SETTINGS_PATH, ConfigError, load_config
from .dbproject import check_dbproject
from .layout import check_layout
from .migrations import accept_docs_state, check_migrations
from .model import Violation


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
    found = check_layout(cfg) + check_dbproject(cfg) + check_migrations(cfg, update_state)
    if cfg.architecture:
        found += check_tree(cfg)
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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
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
        accept_docs_state(load_config(Path(args.root)))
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
