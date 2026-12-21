"""Debt CLI: list shortcut: comments as a ledger."""
import argparse
import json
import os
import sys
from pathlib import Path

from omi_skills.debt.adapters.git_hits import GitBlame, GitHits
from omi_skills.debt.adapters.walk_hits import WalkHits
from omi_skills.debt.domain.ledger_text import render
from omi_skills.debt.use_cases.ledger import ledger


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="omi-debt", description="List shortcut: comments as a debt ledger.")
    p.add_argument("folder", nargs="?", default="", help="limit to this folder, relative to --root")
    p.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p.add_argument("--marker", default="shortcut", help="marker word (default: shortcut)")
    p.add_argument("--blame", action="store_true", help="add the author of each line (git projects)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", help="also write the ledger to this file")
    args = p.parse_args(argv)
    root = Path(args.root)
    folder = args.folder.replace("\\", "/").strip("/")
    if not (root / folder).is_dir():
        print(f"omi-debt: no folder '{folder or root}'", file=sys.stderr)
        return 2
    rows = ledger(root, GitHits(), WalkHits(), GitBlame(), folder, args.marker, args.blame)
    text = json.dumps(rows, ensure_ascii=False) if args.json else render(rows)
    print(text)
    if args.out:
        (root / args.out).write_text(text + "\n", encoding="utf-8")
        print(f"omi-debt: wrote {args.out}")
    return 0
