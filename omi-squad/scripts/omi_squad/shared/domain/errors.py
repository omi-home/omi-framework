"""Squad errors: a user error, a bad root or config, or unavailable infrastructure."""


class SquadError(Exception):
    """A user error. CLI exit 1."""


class DirtyHost(SquadError):
    """A host repo with uncommitted changes: it cannot be synced from the hub."""


class ConfigError(Exception):
    """A bad root or config. CLI exit 2."""


class InfraError(Exception):
    """Docker, hub, harness or board unavailable. CLI exit 3."""


class DockerTimeout(InfraError):
    """A docker call that ran past its timeout: an InfraError like any other, told apart so a hung harness
    run stops as `stalled` instead of `infra`. Carries the partial stdout/stderr the call produced by then
    (TimeoutExpired's output/stderr, decoded), so the caller can keep the stalled run's last output."""

    def __init__(self, message: str, *, stdout: str = "", stderr: str = ""):
        super().__init__(message)
        self.stdout, self.stderr = stdout, stderr
