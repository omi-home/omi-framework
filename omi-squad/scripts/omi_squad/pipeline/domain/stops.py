"""Stops: where a pipeline ends, and which items wait for main (pure)."""
import re
from dataclasses import dataclass

from ...shared.domain.errors import SquadError
from ...shared.domain.resume_round import resume_round

ACTIVE = ("running", "fixing", "gate", "review", "merging")
# stops that never count as an attempt (a usage limit or an infra failure cut the run short)
UNCOUNTED = ("quota", "infra")
# stops that park the item; conflict/gate_fail only come from a `merge` of an item main queued from `waiting`
WAIT_FOR_MAIN = ("findings", "needs_decision", "blocked", "max_attempts", "infra", "conflict", "gate_fail", "stalled",
                 "scope", "uncollected", "locked")


@dataclass
class Stop:
    key: str
    kind: str     # merged | blocked | needs_decision | findings | max_attempts | infra | refused | sync | quota
    #               | conflict | gate_fail | suite_fail | stalled | scope | uncollected
    #               | locked
    detail: str
    sync: "Stop | None" = None   # a `sync` stop riding on a `merged` one (a refused per-merge host sync)


def needs_main(stop: Stop) -> bool:
    return stop.kind != "merged"


def uncollected_stop(key: str, paths: list[str]) -> Stop:
    """A new test file no verify command collects: stop for main (workspace config), naming the paths."""
    return Stop(key, "uncollected",
                f"{', '.join(paths)}; add them to a verify command in .omi/omi-setting.json")


def locked_stop(key: str, error: str, rerun: str) -> Stop:
    """A lock conflict (the board's `locked: <path> (<holder>), ...`): stop for main, naming the paths and
    their holders; `rerun` is the command the refused run named, to run once the holders have merged. Any other board error is not a
    lock conflict and is raised again."""
    if "locked: " not in error:
        raise SquadError(error)
    paths = error.split("locked: ", 1)[-1].strip()
    holders = list(dict.fromkeys(re.findall(r"\(([A-Z0-9]{2,10}-\d+)\)", paths)))
    if not holders:
        return Stop(key, "locked", paths)
    return Stop(key, "locked", f"{paths}; rerun `{rerun}` after {', '.join(holders)} merge")


def infra_resume(key: str, stage: str | None, round_file: str | None) -> str:
    """The command that resumes a task parked at an `infra` stop: `run` while it was running, the round's
    (`resume_round`) while fixing, else `gate`. Each starts with `omi_squad.py `."""
    if stage == "running":
        return f"omi_squad.py run {key}"
    return resume_round(key, round_file if stage == "fixing" else None)


def start_after_quota(state: dict, has_report: bool) -> str | None:
    """Where `run` goes on after a usage limit stopped the task: `gate`, `fix` (the round of `round_file` again) or
    None, from the start. `has_report`: the engineer's report says DONE; at the stage `review` the gate has passed
    already, so the run goes on at the gate whatever the report says."""
    if state.get("last_stop") != "quota":
        return None
    stage = state.get("stage_before_wait")
    if stage == "review":
        return "gate"
    if stage == "fixing" and state.get("round_file"):
        return "fix"
    return "gate" if has_report and stage in ("gate", "fixing") else None


def stage_before_wait(item: dict, state: dict) -> str | None:
    """The item's stage, or for a waiting item the stage it stopped at (`state` is the item's run state)."""
    if item["stage"] == "waiting":
        return state.get("stage_before_wait")
    return item["stage"]


def waits_for_main(item: dict) -> bool:
    """Blocked, or parked at stage `waiting`: not running, but its sessions must survive. An item at stage
    `review` is running (a re-review in progress), whatever `last_stop` still says from the round before."""
    return item["status"] == "blocked" or item["stage"] == "waiting"
