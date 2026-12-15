"""Board errors: BoardError (exit 1) and RootError (exit 2)."""


class BoardError(Exception):
    """A user error: unknown key, bad value, conflict. CLI exit 1."""


class RootError(Exception):
    """A bad root or config. CLI exit 2."""
