"""Slot names per kind: eng/rev follow max_parallel, gate is capped by gate_slots."""
from ...shared.domain.squad import Squad


def _names(sq: Squad, kind: str) -> list[str]:
    if kind == "eng":
        return [f"eng-{n}" for n in range(1, sq.max_parallel + 1)]
    if kind == "rev":
        return [f"rev-{n}" for n in range(1, sq.max_parallel + 1)]
    if kind == "gate":
        return [f"gate-{n}" for n in range(1, min(sq.gate_slots, sq.max_parallel) + 1)]
    raise ValueError(f"unknown slot kind {kind}")
