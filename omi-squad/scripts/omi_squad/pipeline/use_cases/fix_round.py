"""A fix round: resume the engineer on a message file, counted as an attempt unless it is an answer or never ran."""
from pathlib import PurePath

from . import run_task as run_task_use
from ..domain.stops import UNCOUNTED, Stop
from ..ports import Ports
from ...shared.domain.errors import InfraError
from ...shared.domain.squad import Squad


def refund(p: Ports, key: str) -> None:
    """Give a counted round its attempt back (an infra failure is never an attempt)."""
    state = p.state.load(key)
    state["attempts"] -= 1
    p.state.save(key, state)


def fix_round(p: Ports, sq: Squad, key: str, message_file: str, count: bool = True,
              profile: str | None = None) -> Stop | None:
    state = p.state.load(key)
    if count and state["attempts"] >= sq.max_attempts:
        # A refused round is not an attempt: no count, no resume (main retries explicitly with --retry).
        p.board.move_status(key, "blocked")
        p.board.finding("release", "--item", key)
        return run_task_use._max_attempts(key, state["attempts"], sq.max_attempts)
    state["round_file"] = PurePath(message_file).name
    state["round_counted"] = count
    if count:
        state["attempts"] += 1
    p.state.save(key, state)
    try:
        p.board.move_stage(key, "fixing")
        p.agents.refresh_packet(key)
        stop = run_task_use._outcome_stop(key, p.agents.resume(key, message_file, profile))
    except InfraError:
        if count:   # an infra failure raised before any outcome is no more an attempt than an infra stop
            refund(p, key)
        raise
    if count and stop and stop.kind in UNCOUNTED:   # a usage limit / infra failure is never an attempt
        refund(p, key)
    return stop
