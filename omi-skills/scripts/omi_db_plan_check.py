#!/usr/bin/env python3
"""Flag risky statements in a generated deploy (diff) script before a person approves it.

python omi_db_plan_check.py <script.sql>

Prints `<file>:<line>: <kind>` per finding; exit 1 when there are any, 0 otherwise.
PostgreSQL (pgschema) plans drops and type changes without a data-loss guard.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from omi_skills.entry.db_plan_check_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
