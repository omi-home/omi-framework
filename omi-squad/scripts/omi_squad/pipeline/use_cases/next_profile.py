"""After two failed rounds on one profile, the coming counted round prefers another profile."""
from ..ports import Ports
from ...shared.domain.errors import SquadError

FAILED_ROUNDS = 2
LEVELS = ("low", "medium", "high")


def forget_failure(state: dict) -> None:
    """Undo the failure counted for the last round, if any."""
    name = state.pop("round_failed_profile", None)
    if name is None:
        return
    fails = state.get("profile_fails") or {}
    if name in fails:
        fails[name] -= 1
        if fails[name] <= 0:
            del fails[name]


def next_profile(p: Ports, key: str) -> str | None:
    """The profile the coming counted round must run on; None leaves the pick as today."""
    last = p.agents.last_run(key, "engineer")
    if not last or not last.get("profile"):
        return None
    name = last["profile"]
    state = p.state.load(key)
    fails = state.setdefault("profile_fails", {})
    fails[name] = fails.get(name, 0) + 1
    state["round_failed_profile"] = name
    p.state.save(key, state)
    if state.get("named_profile") == name or fails[name] < FAILED_ROUNDS:
        return None
    exclude = tuple(sorted(n for n, count in fails.items() if count >= FAILED_ROUNDS))
    levels = LEVELS[LEVELS.index(p.board.show(key)["effective_level"]):]
    for level in levels:
        try:
            return p.board.pick_for("engineer", level, exclude=exclude)["profile"]
        except SquadError as exc:
            if not str(exc).startswith("quota:"):
                raise
    return None
