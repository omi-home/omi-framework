#!/usr/bin/env python3
"""Write a PostgreSQL database project's schema.sql: one \\i line per object file, in load order.

python omi_db_entry.py [--root DIR] [--app PATH] [--check]

pgschema reads schema.sql, needs referenced tables first, and plans a DROP for any object
whose file is left out, so the file is generated, never edited by hand.
--check: exit 1 when schema.sql differs from what would be written. Exit 2 on an invalid
config or when no PostgreSQL database project is found.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from omi_skills.entry.db_entry_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
