"""How many CPUs a gate container gets: a share of the host, or OMI_GATE_CPUS."""
from .errors import ConfigError


def cpu_limit(cpus: int, gate_slots: int, wanted: str | None) -> int:
    """The CPUs a gate may use: `wanted` (`OMI_GATE_CPUS`) when set, else at least 2 and at most 4 of the
    host's share per gate slot, never above the host's CPUs."""
    if wanted is not None:
        try:
            limit = int(wanted)
        except ValueError:
            limit = 0
        if limit <= 0:
            raise ConfigError("OMI_GATE_CPUS must be a whole number above 0")
        return min(limit, cpus)
    return max(1, min(cpus, 4, max(2, cpus // gate_slots)))
