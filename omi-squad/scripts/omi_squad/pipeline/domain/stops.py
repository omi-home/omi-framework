"""Stops: where a pipeline ends, and which items wait for main (pure)."""
from dataclasses import dataclass

ACTIVE = ("running", "fixing", "gate", "review", "merging")
# stops that park the item; conflict/gate_fail only come from a `merge` of an item main queued from `waiting`
WAIT_FOR_MAIN = ("findings", "needs_decision", "blocked", "max_attempts", "infra", "conflict", "gate_fail", "stalled",
                 "scope", "uncollected")


@dataclass
class Stop:
    key: str
    kind: str     # merged | blocked | needs_decision | findings | max_attempts | infra | refused | sync | quota
    #               | conflict | gate_fail | suite_fail | stalled | scope | uncollected
    detail: str
    sync: "Stop | None" = None   # a `sync` stop riding on a `merged` one (a refused per-merge host sync)


def needs_main(stop: Stop) -> bool:
    return stop.kind != "merged"


def auto_scope(path: str, files: list[str]) -> bool:
    """True when `path` is a test, doc or README file of a plugin that already has a path in `files`:
    under `<plugin>/tests/` or `<plugin>/docs/`, or `<plugin>/README.md`. Everything else (code, CSS,
    JS, another plugin's files) is False. Every ancestor prefix of a listed file is a candidate plugin
    prefix, so a nested plugin path (`omi-board/tests/...` with `omi-board/...` listed) also counts."""
    prefixes = {"/".join(f.split("/")[:i]) for f in files for i in range(1, len(f.split("/")))}
    parts = path.split("/")
    for i in range(1, len(parts)):
        prefix, rest = "/".join(parts[:i]), "/".join(parts[i:])
        if prefix in prefixes and (rest.startswith("tests/") or rest.startswith("docs/") or rest == "README.md"):
            return True
    return False


def uncollected_stop(key: str, paths: list[str]) -> Stop:
    """A new test file no verify command collects: stop for main (workspace config), naming the paths."""
    return Stop(key, "uncollected",
                f"{', '.join(paths)}; add them to a verify command in .omi/omi-setting.json")


def stage_before_wait(item: dict, state: dict) -> str | None:
    """The item's stage, or for a waiting item the stage it stopped at (`state` is the item's run state)."""
    if item["stage"] == "waiting":
        return state.get("stage_before_wait")
    return item["stage"]


def waits_for_main(item: dict) -> bool:
    """Blocked, or parked at stage `waiting`: not running, but its sessions must survive. An item at stage
    `review` is running (a re-review in progress), whatever `last_stop` still says from the round before."""
    return item["status"] == "blocked" or item["stage"] == "waiting"
