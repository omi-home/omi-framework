#!/usr/bin/env python3
"""Wrapper: run omi-lint's omi_db_plan_check.py (same arguments, output and exit code)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from omi_skills.shared.adapters.lint_plugin import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run("omi_db_plan_check.py"))
