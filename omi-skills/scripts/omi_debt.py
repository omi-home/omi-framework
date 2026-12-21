#!/usr/bin/env python3
"""Shortcut ledger: every `shortcut: <ceiling>, <upgrade>` comment, grouped by file.

python omi_debt.py [--root DIR] [--marker WORD] [--blame] [--json] [--out FILE] [folder]

Skips what .gitignore ignores (via `git grep --no-index --exclude-standard`; without git,
a plain walk that skips dependency and build folders). Markdown is skipped: it documents
the convention, it does not carry debt.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from omi_skills.entry.debt_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
