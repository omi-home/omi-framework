#!/usr/bin/env python3
"""Print the Mermaid erDiagram of a project's database, so docs are drawn by a script.

python omi_db_docs.py [--root DIR] [--app PATH] [--tables a,b,...] [--list]

Reads a database project's table files (or a backend's migrations), merges later ADD
COLUMN and foreign keys, and prints a ```mermaid block for docs/<feature>.md.
--tables keeps only those entities but keeps their relationships; --list prints table names.
Exit 2 with one line on an invalid config or when no app has a database.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from omi_skills.entry.db_docs_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
