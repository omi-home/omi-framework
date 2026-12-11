"""Squad errors: a user error, a bad root or config, or unavailable infrastructure."""


class SquadError(Exception):
    """A user error. CLI exit 1."""


class ConfigError(Exception):
    """A bad root or config. CLI exit 2."""


class InfraError(Exception):
    """Docker, hub, harness or board unavailable. CLI exit 3."""
