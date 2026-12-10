"""Harnesses: the agent CLIs a squad profile can run. One module per harness."""
from . import claudecode, opencode

HARNESSES = {"claudecode": claudecode, "opencode": opencode}


def describe() -> dict:
    return {name: {"accounts": sorted(h.ACCOUNTS), "efforts": list(h.EFFORTS)} for name, h in HARNESSES.items()}
