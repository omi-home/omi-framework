"""Pytest setup: the tests folder on sys.path, so helpers and fakes import from any test folder."""
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
