"""Harness adapters: one module per agent CLI. `runs`, `pipeline` and `docker` reach a harness only through
`adapter(name)`; every adapter module has the same interface (see claudecode)."""
from omi_squad.shared.domain.errors import ConfigError

from . import claudecode, opencode

ADAPTERS = {"claudecode": claudecode, "opencode": opencode}


def adapter(name: str | None):
    """The adapter module of a harness name; None (a run file older than the adapter split) is Claude Code."""
    if name is None:
        return claudecode
    try:
        return ADAPTERS[name]
    except KeyError:
        raise ConfigError(f"unknown harness '{name}'") from None
