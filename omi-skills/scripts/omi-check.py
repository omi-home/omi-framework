#!/usr/bin/env python3
"""omi-check entry point: python omi-check.py [--root DIR] [--warn] [--json]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # "→" on Windows consoles
from omi_skills.entry.check_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
