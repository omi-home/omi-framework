"""Harnesses: the agent CLIs a squad profile can run. One module per harness."""
from . import claudecode, opencode

HARNESSES = {"claudecode": claudecode, "opencode": opencode}


def describe() -> dict:
    return {name: {"accounts": sorted(h.ACCOUNTS), "models": {p: list(m) for p, m in h.MODELS.items()},
                   "efforts": list(h.EFFORTS)} for name, h in HARNESSES.items()}
