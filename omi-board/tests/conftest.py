"""Pytest setup: the tests folder on sys.path, so helpers import from any test folder."""
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
SCRIPTS = str(Path(__file__).resolve().parent.parent / "scripts")
for path in (HERE, SCRIPTS):
    if path not in sys.path:
        sys.path.insert(0, path)
