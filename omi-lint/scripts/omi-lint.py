#!/usr/bin/env python3
"""omi-lint entry point: python omi-lint.py check|plan|baseline|db docs|entry|plan-check ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # "→" on Windows consoles
from omi_lint.entry.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
